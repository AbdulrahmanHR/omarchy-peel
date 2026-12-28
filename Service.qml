import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Io
import qs.Commons as Commons
import "Labels.js" as Labels
import "Shared.js" as Shared

// Peel's always-loaded half: Hyprland binds, the drag catcher and the job queue.
//
// bin/peel-binds adds non-consuming binds at run time (nothing goes into the
// user's config) that post custom events: "peel lmb down|up" for the left
// button and "peel arm <wheel>" for each wheel's key. Only a key tap while the
// button is held arms the catcher, so typing never maps anything.
//
// Every command is an argv array; the only values that reach one are wheel
// and format ids from peel itself and paths from a drop.
Item {
  id: root

  property var shell: null
  property var manifest: null

  readonly property string pluginFolder: decodeURIComponent(
    String(Qt.resolvedUrl(".")).replace(/^file:\/\//, "").replace(/\/$/, ""))
  readonly property string peelBin: pluginFolder + "/bin/peel"
  readonly property string bindsBin: pluginFolder + "/bin/peel-binds"
  readonly property string toolBin: pluginFolder + "/bin/peel-tool"

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  // --- config ---------------------------------------------------------------

  property var config: ({ keys: { convert: "Shift_L", tools: "Control_L", actions: "Alt_L" } })
  property var keyOptions: []
  // Everything `peel config --json` describes: key choices, quality presets,
  // advanced fields (with each preset's value) and output locations.
  property var options: ({})
  property string configPath: ""
  // Tool option schema (`options.tools` of `peel config --json`) and the saved
  // value of every remembered field, keyed by field key.
  property var toolFields: []
  property var effectiveTools: ({})
  // Two separate failures, each with its own message for the panel: the key
  // binds could not be registered, or a setting was turned down.
  property string bindsError: ""
  property string configError: ""
  // Why jobs cannot save where the settings say; "" when they can.
  property string outputError: ""

  function reloadConfig() {
    if (!configProc.running) configProc.running = true
  }

  function setKey(wheel, key) {
    setConfig("keys." + wheel, key)
  }

  // name: "quality", "advanced.video.crf", "output.location", ...; value is a
  // string as the CLI takes it ("default" clears an advanced override).
  // peel validates; a rejected value lands in configError for the panel, and
  // stays there until the next change (not just the next one in the queue).
  function setConfig(name, value) {
    if (!setKeyProc.running && !configQueue.length) configError = ""
    // Queued, not dropped: stepping a value quickly in the panel sends several
    // sets while one is still running. A later set of the same name wins.
    configQueue = configQueue.filter(item => item.name !== String(name))
      .concat([{ name: String(name), value: String(value) }])
    nextConfigSet()
  }

  // What a command printed about its failure, without its own name in front.
  function message(text) { return String(text).trim().replace(/^peel(-\w+)?: /, "") }

  property var configQueue: []

  function nextConfigSet() {
    if (setKeyProc.running || !configQueue.length) return
    var item = configQueue[0]
    configQueue = configQueue.slice(1)
    setKeyProc.command = [root.peelBin, "config", "set", item.name, item.value]
    setKeyProc.running = true
  }

  Process {
    id: configProc
    command: [root.peelBin, "config", "--json"]
    stdout: StdioCollector {
      onStreamFinished: {
        try {
          var data = JSON.parse(text)
          root.config = data.config
          root.keyOptions = data.options.keys
          root.options = data.options
          root.toolFields = data.options.tools || []
          root.effectiveTools = data.effectiveTools || data.options.effectiveTools || {}
          root.configPath = data.path
          root.outputError = data.outputError || ""
        } catch (e) {
          console.warn("peel: cannot read config: " + e)
        }
        root.registerBinds()
      }
    }
  }

  Process {
    id: setKeyProc
    stderr: StdioCollector { id: setKeyErr }
    onExited: (code) => {
      if (code !== 0) root.configError = root.message(setKeyErr.text) || strings.t("error.settingFallback")
      if (root.configQueue.length) root.nextConfigSet()
      else root.reloadConfig()
    }
  }

  FileView {
    path: root.configPath
    watchChanges: root.configPath !== ""
    printErrors: false
    onFileChanged: root.reloadConfig()
  }

  // --- binds ----------------------------------------------------------------

  function registerBinds() {
    if (bindsProc.running) { bindsAgain = true; return }
    bindsProc.running = true
  }
  property bool bindsAgain: false

  Process {
    id: bindsProc
    command: [root.bindsBin, "register"]
    stderr: StdioCollector { id: bindsErr }
    onExited: (code) => {
      root.bindsError = code === 0 ? "" : (root.message(bindsErr.text) || strings.t("error.bindsFallback"))
      if (code !== 0) console.warn("peel: " + root.bindsError)
      if (root.bindsAgain) { root.bindsAgain = false; root.registerBinds() }
    }
  }

  // A config reload drops run-time binds; add them back once it settles.
  Timer {
    id: rebindTimer
    interval: 600
    onTriggered: root.registerBinds()
  }

  Component.onCompleted: {
    Shared.setService(root)
    reloadConfig()
    findLocalsend()
  }
  Component.onDestruction: {
    if (Shared.service === root) Shared.setService(null)
    Quickshell.execDetached([root.bindsBin, "unregister"])
  }

  // --- arming -----------------------------------------------------------------

  property bool lmbDown: false

  Connections {
    target: Hyprland
    function onRawEvent(event) {
      if (!event) return
      var name = String(event.name)
      if (name === "configreloaded") { rebindTimer.restart(); return }
      if (name !== "custom") return
      var parts = String(event.data).split(" ")
      if (parts[0] !== "peel") return
      if (parts[1] === "lmb") {
        root.lmbDown = parts[2] === "down"
        if (!root.lmbDown) catcher.buttonReleased()
      } else if (parts[1] === "arm" && root.lmbDown) {
        catcher.arm(parts[2])
      }
    }
  }

  Catcher {
    id: catcher
    service: root
  }

  // --- keyboard path ------------------------------------------------------------

  // Files copied in a file manager, then a shortcut:
  //   omarchy-shell peel wheel convert      (qs ipc call peel wheel convert)
  Commons.ShellIpc {
    target: "peel"
    function wheel(mode: string): string {
      root.openFromClipboard(mode)
      return "ok"
    }
  }

  property string pendingMode: "convert"

  function openFromClipboard(mode) {
    pendingMode = mode || "convert"
    if (!clipProc.running) clipProc.running = true
  }

  function clipboardPaths(text) {
    var out = []
    var lines = String(text).split(/\r?\n/)
    for (var i = 0; i < lines.length; i++) {
      var line = lines[i].trim()
      if (!line || line.charAt(0) === "#") continue
      if (line.indexOf("file://") === 0) line = Labels.decodePath(line.substring(7).replace(/^localhost/, ""))
      if (line.charAt(0) === "/" && out.indexOf(line) < 0) out.push(line)
    }
    return out
  }

  // text/uri-list first (GTK file managers), then plain paths, one per line.
  // wl-paste or hyprctl hanging must not leave the keyboard path dead.
  Timer {
    id: clipGuard
    interval: 3000
    running: clipProc.running || cursorProc.running
    onTriggered: { clipProc.running = false; cursorProc.running = false }
  }

  Process {
    id: clipProc
    command: ["sh", "-c", "wl-paste --no-newline --type text/uri-list 2>/dev/null || wl-paste --no-newline 2>/dev/null"]
    stdout: StdioCollector {
      onStreamFinished: {
        var paths = root.clipboardPaths(text)
        if (!paths.length) {
          root.notify(strings.t("notify.clipboardEmpty"), strings.t("notify.clipboardEmpty.body"))
          return
        }
        cursorProc.paths = paths
        cursorProc.running = true
      }
    }
  }

  Process {
    id: cursorProc
    property var paths: []
    command: ["hyprctl", "cursorpos", "-j"]
    stdout: StdioCollector {
      onStreamFinished: {
        var pos = { x: 0, y: 0 }
        try { pos = JSON.parse(text) } catch (e) {}
        catcher.openKeyboard(root.pendingMode, cursorProc.paths, pos.x, pos.y)
      }
    }
  }

  // --- jobs -------------------------------------------------------------------

  // Queue of { id, wheel, target, label, files, state, pct, done, failed, outputs, error }.
  property var jobs: []
  property int nextJobId: 1
  readonly property var activeJob: jobs.length && jobs[0].state === "running" ? jobs[0] : null
  readonly property int pendingCount: jobs.filter(j => j.state === "queued" || j.state === "running").length
  property var history: []

  // What the dropped files can become (wheel "convert", from peel) or have
  // done to them (wheel "tools", from peel-tool): callback([{ id, label }], missing),
  // where missing names the programs some tools could not be offered without.
  function targetsFor(wheel, paths, callback) {
    var command = wheel === "tools"
      ? [root.toolBin, "targets", "--json", "--"].concat(paths)
      : [root.peelBin, "targets", "--json", "--"].concat(paths)
    var proc = targetsComponent.createObject(root, { command: command, listKey: wheel === "tools" ? "tools" : "convert", callback: callback })
    proc.running = true
  }

  Component {
    id: targetsComponent
    Process {
      id: tp
      property string listKey: "convert"
      property var callback: null
      property bool delivered: false

      // Exactly one callback, then gone: on output, on exit without output,
      // or after 8 s if the process never started or hangs.
      function finish(list, missing) {
        if (delivered) return
        delivered = true
        running = false
        if (callback) callback(list, missing || [])
        destroy()
      }

      stdout: StdioCollector {
        onStreamFinished: {
          var list = [], missing = []
          try {
            var data = JSON.parse(text)
            missing = data.missing || []
            list = (data[tp.listKey] || []).map(t => ({
              id: t.ext || t.id,
              label: tp.listKey === "tools" ? strings.t("tool." + t.id, t.label) : t.label,
              options: t.options || [],
              ask: t.ask === true,
              description: tp.listKey === "tools"
                ? strings.t("tool." + t.id + ".description", "")
                : root.config.output && root.config.output.location === "folder"
                  ? strings.t("convert.folder").arg(t.label)
                  : root.outputError ? strings.t("convert.unknown") : strings.t("convert.beside").arg(t.label)
            }))
          } catch (e) {}
          tp.finish(list, missing)
        }
      }
      // tp is null by then if output already delivered and destroyed it.
      onExited: Qt.callLater(() => { if (tp) tp.finish([]) })
      property Timer guard: Timer { interval: 8000; running: true; onTriggered: tp.finish([]) }
    }
  }

  // `peel-tool info`: callback({ files: [{ path, kind, pages? }] }); {} on failure.
  function infoFor(paths, callback) {
    var proc = jsonComponent.createObject(root, {
      command: [root.toolBin, "info", "--json", "--"].concat(paths), callback: callback })
    proc.running = true
  }

  // `peel-tool check`: callback({ ok, error, outputs, summary }); a failure to
  // run at all comes back as ok: false with an error.
  // opts: { key: value }.
  function checkTool(tool, opts, paths, callback) {
    var optArgs = []
    var keys = Object.keys(opts || {})
    for (var i = 0; i < keys.length; i++) optArgs.push("--opt", keys[i] + "=" + String(opts[keys[i]]))
    var proc = jsonComponent.createObject(root, {
      command: [root.toolBin, "check", "--json", "--tool", tool].concat(optArgs, ["--"], paths),
      callback: callback,
      fallback: { ok: false, error: strings.t("error.check"), outputs: 0, summary: "" } })
    proc.running = true
  }

  Component {
    id: jsonComponent
    Process {
      id: jp
      property var callback: null
      property var fallback: ({})
      property bool delivered: false

      // Exactly one callback, then gone: on output, on exit without output,
      // or after 8 s if the process never started or hangs.
      function finish(value) {
        if (delivered) return
        delivered = true
        running = false
        if (callback) callback(value)
        destroy()
      }

      stdout: StdioCollector {
        onStreamFinished: {
          var value = jp.fallback
          try { value = JSON.parse(text) } catch (e) {}
          jp.finish(value)
        }
      }
      onExited: Qt.callLater(() => { if (jp) jp.finish(jp.fallback) })
      property Timer guard: Timer { interval: 8000; running: true; onTriggered: jp.finish(jp.fallback) }
    }
  }

  // opts: optional { key: value } of tool options; every value goes in as one
  // "--opt key=value" argv pair (peel-tool validates).
  function enqueue(wheel, target, label, paths, opts) {
    var job = { id: nextJobId++, wheel: wheel, target: target, label: label, files: paths,
                opts: opts || {},
                state: "queued", pct: 0, index: 0, done: 0, failed: 0, outputs: [], error: "" }
    jobs = jobs.concat([job])
    pump()
  }

  function updateJob(id, change) {
    jobs = jobs.map(j => j.id === id ? Object.assign({}, j, change) : j)
  }

  function pump() {
    if (jobProc.running || !jobs.length || jobs[0].state === "running") return
    var job = jobs[0]
    updateJob(job.id, { state: "running" })
    jobProc.jobId = job.id
    var optArgs = []
    var keys = Object.keys(job.opts || {})
    for (var i = 0; i < keys.length; i++) optArgs.push("--opt", keys[i] + "=" + String(job.opts[keys[i]]))
    jobProc.command = job.wheel === "tools"
      ? [root.toolBin, "run", "--tool", job.target].concat(optArgs, ["--progress", "--notify", "--"], job.files)
      : [root.peelBin, "convert", "--to", job.target, "--progress", "--notify", "--"].concat(job.files)
    jobProc.running = true
  }

  Process {
    id: jobProc
    property int jobId: 0
    stdout: SplitParser {
      onRead: (line) => {
        var ev
        try { ev = JSON.parse(line) } catch (e) { return }
        var job = root.jobs.find(j => j.id === jobProc.jobId)
        if (!job) return
        if (ev.event === "start") root.updateJob(job.id, { index: ev.index, pct: 0 })
        else if (ev.event === "progress") root.updateJob(job.id, { pct: ev.pct })
        else if (ev.event === "done") root.updateJob(job.id, { done: job.done + 1, outputs: job.outputs.concat(ev.outputs || [ev.output]) })
        else if (ev.event === "finished") root.updateJob(job.id, { finished: true })
        else if (ev.event === "error") root.updateJob(job.id, { failed: job.failed + 1, error: ev.message })
      }
    }
    onExited: (code) => {
      var job = root.jobs.find(j => j.id === jobProc.jobId)
      if (job) {
        // A non-zero exit, or no "finished" event, is a failure even when no
        // "error" event arrived (crash, kill, bad option).
        var broken = code !== 0 || !job.finished
        if (broken && !job.failed) job = Object.assign({}, job, { failed: 1, error: job.error || strings.t("error.stopped").arg(code) })
        root.history = [Object.assign({}, job, { state: job.failed ? "failed" : "done", pct: 100 })]
          .concat(root.history).slice(0, 20)
        root.jobs = root.jobs.filter(j => j.id !== job.id)
        if (job.failed) root.reloadConfig()  // for outputError
      }
      root.pump()
    }
  }

  // --- actions ------------------------------------------------------------------

  // LocalSend is optional, so its action is offered only where the program is.
  // Looked up at start and again each time a wheel closes, for the next one: the
  // answer must not move the segments under the pointer.
  property bool localsendFound: false

  function findLocalsend() {
    if (!localsendProc.running) localsendProc.running = true
  }

  Connections {
    target: catcher
    function onMappedChanged() { if (!catcher.mapped) root.findLocalsend() }
  }

  Process {
    id: localsendProc
    command: ["sh", "-c", "command -v localsend >/dev/null 2>&1"]
    onExited: (code) => { root.localsendFound = code === 0 }
  }

  readonly property var actionSegments: ["copy-path", "copy-file", "terminal", "localsend", "open"]
    .filter(id => id !== "localsend" || root.localsendFound)
    .map(id => ({ id: id, label: strings.t("action." + id), description: strings.t("action." + id + ".description") }))

  // A big selection must not flood the desktop with windows: past these limits
  // only the first ones open, and a notification says so.
  readonly property int maxOpenFiles: 10
  readonly property int maxTerminals: 4

  function notify(summary, body) {
    Quickshell.execDetached(["notify-send", "-a", "Peel", "--", summary, body || ""])
  }

  function openLimited(list, max, messageKey, open) {
    list.slice(0, max).forEach(open)
    if (list.length > max)
      notify(Labels.fill(strings.tn(messageKey, list.length),
        [Commons.I18n.formatNumber(list.length), Commons.I18n.formatNumber(max)]))
  }

  function runAction(id, paths) {
    if (!paths.length) return
    if (id === "copy-path") Quickshell.execDetached(["wl-copy", "--", paths.join("\n")])
    else if (id === "copy-file")
      Quickshell.execDetached(["wl-copy", "--type", "text/uri-list", "--",
                               paths.map(p => "file://" + p.split("/").map(encodeURIComponent).join("/")).join("\r\n")])
    else if (id === "terminal") {
      // One terminal per folder the files are in, so usually just one.
      var folders = paths.map(p => p.substring(0, p.lastIndexOf("/")) || "/")
        .filter((dir, i, all) => all.indexOf(dir) === i)
      openLimited(folders, maxTerminals, "notify.terminalLimited",
        dir => Quickshell.execDetached(["setsid", "uwsm-app", "--", "xdg-terminal-exec", "--dir=" + dir]))
    }
    else if (id === "localsend") Quickshell.execDetached(["setsid", "uwsm-app", "--", "localsend", "--headless", "send"].concat(paths))
    else if (id === "open")  // xdg-open takes one file at a time
      openLimited(paths, maxOpenFiles, "notify.openLimited", path => Quickshell.execDetached(["xdg-open", path]))
  }
}
