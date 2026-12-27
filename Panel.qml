import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Labels.js" as Labels
import "Shared.js" as Shared

// Peel bar widget: a convert icon (with live progress while a job runs) and a
// small keyboard-driven panel with the wheel keys and the recent jobs.
// State comes from Service.qml, fetched through the scoped shell facade.
Panel {
  id: root
  // Peel's own accent, the same blue as the wheel
  readonly property color peelBlue: "#4a9eff"
  moduleName: "io.github.abdulrahmanhr.peel"
  ipcTarget: "io.github.abdulrahmanhr.peel"

  readonly property string pluginId: "io.github.abdulrahmanhr.peel"

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  // Injected by the shell for plugin entry points; falls back to the bar's or Shared.js.
  property var shell: null
  property var sharedPeel: Shared.service
  readonly property var _sharedListener: function(inst) { root.sharedPeel = inst }
  Component.onCompleted: sharedPeel = Shared.subscribe(_sharedListener)
  Component.onDestruction: Shared.unsubscribe(_sharedListener)
  readonly property var shellApi: root.shell ? root.shell : (root.bar ? root.bar.shell : null)
  readonly property var peel: (shellApi && typeof shellApi.serviceFor === "function"
    ? shellApi.serviceFor(pluginId) : null) || sharedPeel

  // Cursor model shared by keyboard and mouse:
  //   convert, tools, actions   key choice rows; selectedIndex is the option
  //   recent                    history list; selectedIndex is the item
  property string focusSection: "convert"
  property int selectedIndex: 0
  property bool cursorActive: false
  //   quality, output, folder, advanced, adv:<field key>, resetall   settings rows
  //   tooloptions, tool:<field key>, toolresetall                      tool option rows

  readonly property color foreground: bar ? bar.foreground : Commons.Color.foreground
  readonly property color urgent: bar ? bar.urgent : Commons.Color.urgent
  // Faded text, not Color.muted: that is under 2.5:1 on most themes.
  readonly property color dim: Util.alpha(foreground, 0.7)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  readonly property var wheels: [{ id: "convert" }, { id: "tools" }, { id: "actions" }]
  readonly property var keyOptions: peel && peel.keyOptions ? peel.keyOptions : []
  readonly property var keys: peel && peel.config && peel.config.keys ? peel.config.keys : ({})
  readonly property var recent: peel && peel.history ? peel.history.slice(0, 5) : []
  readonly property int pendingCount: peel ? peel.pendingCount : 0
  readonly property var activeJob: peel ? peel.activeJob : null
  readonly property bool busy: pendingCount > 0
  readonly property int activePct: activeJob ? Math.round(activeJob.pct) : 0

  function keyLabel(key) {
    var k = String(key)
    if (k === "off") return strings.t("key.off")
    var m = /^(Shift|Control|Alt|Super)_([LR])$/.exec(k)
    if (!m) return k
    var name = m[1] === "Control" ? "Ctrl" : m[1]
    return strings.t(m[2] === "L" ? "key.left" : "key.right").arg(name)
  }

  function usedElsewhere(wheel, key) {
    if (key === "off") return false
    for (var i = 0; i < wheels.length; i++) {
      var other = wheels[i].id
      if (other !== wheel && keys[other] === key) return true
    }
    return false
  }

  // A plural string: %1 is the count, %2 the label if there is one.
  function counted(key, n, label) { return Labels.fill(strings.tn(key, n), [Commons.I18n.formatNumber(n), label || ""]) }

  function dirname(path) {
    var p = String(path)
    var i = p.lastIndexOf("/")
    return i > 0 ? p.substring(0, i) : "/"
  }

  function basename(path) {
    var p = String(path)
    return p.substring(p.lastIndexOf("/") + 1)
  }

  function jobLabel(job) {
    return job.wheel === "tools" ? strings.t("tool." + job.target, String(job.label)) : String(job.label)
  }

  function jobText(job) {
    return counted("job.summary", job.files ? job.files.length : 0, jobLabel(job))
  }

  readonly property string iconGlyph: "󰓡"
  readonly property string percentText: strings.t("number.percent").arg(Commons.I18n.formatNumber(activePct))
  // What is running or waiting now; "" when nothing is.
  readonly property string busyText: {
    if (!busy) return ""
    if (!activeJob) return counted("job.queued", pendingCount)
    return counted(activeJob.wheel === "tools" ? "job.runningTool" : "job.converting", activeJob.files.length,
      jobLabel(activeJob))
  }
  readonly property string barTooltip: {
    if (!peel) return strings.t("panel.noService")
    if (!busy) return "Peel"
    return "Peel\n" + (activeJob ? Labels.fill(strings.t("job.withPercent"), [Commons.I18n.formatNumber(activePct), busyText]) : busyText)
  }

  // Names a wheel that does have a drag key, Convert before the others.
  readonly property string idleHint: {
    for (var i = 0; i < wheels.length; i++) {
      var id = wheels[i].id
      var key = keys[id] === undefined ? (id === "convert" ? "Shift_L" : "off") : String(keys[id])
      if (key !== "off") return strings.t("panel.idle." + id).arg(keyLabel(key))
    }
    return strings.t("panel.idle.off")
  }
  // The service outlives a plugin update, so an older one may lack a property.
  readonly property string bindsError: peel && peel.bindsError ? String(peel.bindsError) : ""
  readonly property string configError: peel && peel.configError ? String(peel.configError) : ""
  readonly property string heroMeta: {
    if (!peel) return strings.t("panel.noService")
    if (bindsError !== "") return strings.t("panel.bindsFailed")
    if (configError !== "") return strings.t("panel.notSaved")
    return busy ? busyText : idleHint
  }

  // ---------- Settings (from `peel config --json`, guarded: all may be {}) ----------
  readonly property var cfg: peel && peel.config ? peel.config : ({})
  readonly property var opts: peel && peel.options ? peel.options : ({})
  readonly property var qualityOptions: opts.quality ? opts.quality : []
  readonly property var advancedFields: opts.advanced ? opts.advanced : []
  readonly property var locationOptions: opts.output && opts.output.location ? opts.output.location : []
  readonly property string quality: cfg.quality ? String(cfg.quality) : "balanced"
  readonly property var overrides: cfg.advanced ? cfg.advanced : ({})
  readonly property string location: cfg.output && cfg.output.location ? String(cfg.output.location) : "beside"
  readonly property string folder: cfg.output && cfg.output.folder ? String(cfg.output.folder) : ""
  readonly property bool folderMode: location === "folder"
  readonly property var overriddenKeys: Object.keys(overrides)
  readonly property var toolFieldsAll: peel && peel.options && peel.options.tools ? peel.options.tools : []
  readonly property var toolOverrides: cfg.tools ? cfg.tools : ({})
  readonly property var toolOverriddenKeys: Object.keys(toolOverrides)
  readonly property var toolEffective: peel && peel.effectiveTools ? peel.effectiveTools : ({})
  readonly property string qualityDescription: {
    for (var i = 0; i < qualityOptions.length; i++)
      if (qualityOptions[i].id === quality)
        return strings.t("quality." + quality + ".description", qualityOptions[i].description || "")
    return ""
  }

  // In-memory only.
  property bool advancedOpen: false
  property bool toolOptionsOpen: false

  readonly property var toolLabels: ({
    "split-pdf": "Split pages", "rotate": "Rotate", "resize-half": "Resize",
    "compress": "Compress", "snapshot": "Snapshot", "trim-silence": "Trim silence",
    "merge-pdf": "Merge PDFs"
  })

  function toolValueByKey(key) {
    if (Object.prototype.hasOwnProperty.call(toolOverrides, key)) return toolOverrides[key]
    if (toolEffective[key] !== undefined) return toolEffective[key]
    for (var i = 0; i < toolFieldsAll.length; i++) if (toolFieldsAll[i].key === key) return toolFieldsAll[i].default
    return undefined
  }

  // Tool fields that are remembered and currently visible, each tagged ns: "tools".
  readonly property var toolFields: {
    var out = []
    for (var i = 0; i < toolFieldsAll.length; i++) {
      var f = toolFieldsAll[i]
      if (f.remember !== true) continue
      if (f.showWhen) {
        var cur = String(toolValueByKey(f.showWhen.key))
        var allowed = f.showWhen.in || []
        var ok = false
        for (var j = 0; j < allowed.length; j++) if (String(allowed[j]) === cur) ok = true
        if (!ok) continue
      }
      var copy = {}
      for (var k in f) copy[k] = f[k]
      copy.ns = "tools"
      out.push(copy)
    }
    return out
  }

  // Fields by group in option order, [{ name, fields: [...] }]. idOf gives a
  // field's group id and nameOf the title to show for it.
  function groupFields(fields, idOf, nameOf) {
    var groups = [], byId = {}
    for (var i = 0; i < fields.length; i++) {
      var id = idOf(fields[i])
      if (!Object.prototype.hasOwnProperty.call(byId, id)) {
        byId[id] = { id: id, name: nameOf(id), fields: [] }
        groups.push(byId[id])
      }
      byId[id].fields.push(fields[i])
    }
    return groups
  }

  // "General" for ask, then one group per tool.
  readonly property var toolGroups: {
    var groups = groupFields(toolFields, f => f.tool || "", id => id === "" ? strings.t("group.general")
      : strings.t("tool." + id, toolLabels[id] || id))
    return groups.filter(g => g.id === "").concat(groups.filter(g => g.id !== ""))
  }

  function isTool(field) { return field.ns === "tools" }

  readonly property var advancedGroups: groupFields(advancedFields, f => f.group || "General",
    id => strings.t("group." + id.toLowerCase(), id))

  function isOverridden(field) {
    return Object.prototype.hasOwnProperty.call(isTool(field) ? toolOverrides : overrides, field.key)
  }

  function effectiveValue(field) {
    if (isTool(field)) return toolValueByKey(field.key)
    if (isOverridden(field)) return overrides[field.key]
    return field.presets ? field.presets[quality] : undefined
  }

  function choiceIndex(field, value) {
    var c = field.choices || []
    for (var i = 0; i < c.length; i++) if (String(c[i].value) === String(value)) return i
    return 0
  }

  function isChips(field) { return Labels.usesChips(field) }
  function isCycle(field) { return field.type === "enum" && !Labels.usesChips(field) }

  function displayValue(field) {
    var v = effectiveValue(field)
    if (v === undefined) return ""
    if (field.type === "enum") {
      var c = field.choices || []
      return c.length ? Labels.choiceLabel(strings, field, c[choiceIndex(field, v)]) : String(v)
    }
    var number = Commons.I18n.formatNumber(v)
    return field.unit ? Labels.fill(strings.t("number.withUnit"), [number, field.unit]) : number
  }

  function setField(field, value) {
    if (peel) peel.setConfig((isTool(field) ? "tools." : "advanced.") + field.key, String(value))
  }

  function resetField(field) {
    if (peel && isOverridden(field)) peel.setConfig((isTool(field) ? "tools." : "advanced.") + field.key, "default")
  }

  function stepField(field, dir) {
    var v = Number(effectiveValue(field))
    var step = field.step || 1
    var next = Math.max(field.min, Math.min(field.max, v + dir * step))
    if (next !== v) setField(field, next)
  }

  function cycleField(field, dir) {
    var c = field.choices || []
    if (!c.length) return
    var i = (choiceIndex(field, effectiveValue(field)) + dir + c.length) % c.length
    setField(field, c[i].value)
  }

  function fieldByKey(key) {
    for (var i = 0; i < advancedFields.length; i++) if (advancedFields[i].key === key) return advancedFields[i]
    return null
  }

  function toolFieldByKey(key) {
    for (var i = 0; i < toolFields.length; i++) if (toolFields[i].key === key) return toolFields[i]
    return null
  }

  // Reset all: every override goes into the service's queue, and the row reads
  // "Resetting…" until they are gone or one was turned down.
  property string resetting: ""   // "", "advanced" or "tools"
  onConfigErrorChanged: settleReset()
  onOverriddenKeysChanged: settleReset()
  onToolOverriddenKeysChanged: settleReset()

  function settleReset() {
    if (configError !== "" || (resetting === "tools" ? toolOverriddenKeys : overriddenKeys).length === 0) resetting = ""
  }

  function resetKeys(what, keys) {
    if (!peel || !keys.length) return
    for (var i = 0; i < keys.length; i++) peel.setConfig(what + "." + keys[i], "default")
    resetting = what
  }

  function resetAll() { resetKeys("advanced", overriddenKeys) }
  function resetAllTools() { resetKeys("tools", toolOverriddenKeys) }

  function chooseFolder() {
    if (!folderProc.running) folderProc.running = true
  }

  Process {
    id: folderProc
    command: ["omarchy-file-select", "--directory", "--title", strings.t("panel.folder.title")]
    stdout: StdioCollector {
      onStreamFinished: {
        var line = String(text).split("\n")[0].trim()
        if (line.indexOf("file://") === 0) line = Labels.decodePath(line.substring(7))
        if (line.charAt(0) === "/" && root.peel) root.peel.setConfig("output.folder", line)
      }
    }
  }

  function chooseLocation(value) {
    if (!peel) return
    if (value !== location) peel.setConfig("output.location", value)
    if (value === "folder" && folder === "") chooseFolder()
  }

  // Sections the cursor can visit, in order; hidden rows are not listed.
  readonly property var sections: {
    if (!peel) return []
    var list = ["convert", "tools", "actions", "quality", "output"]
    if (folderMode) list.push("folder")
    list.push("advanced")
    if (advancedOpen) {
      for (var i = 0; i < advancedFields.length; i++) list.push("adv:" + advancedFields[i].key)
      if (overriddenKeys.length > 0) list.push("resetall")
    }
    if (toolFieldsAll.length > 0) {
      list.push("tooloptions")
      if (toolOptionsOpen) {
        for (var t = 0; t < toolFields.length; t++) list.push("tool:" + toolFields[t].key)
        if (toolOverriddenKeys.length > 0) list.push("toolresetall")
      }
    }
    list.push("recent")
    return list
  }
  onSectionsChanged: {
    if (sections.length && sections.indexOf(focusSection) < 0) {
      focusSection = (focusSection.indexOf("tool") === 0 && sections.indexOf("tooloptions") >= 0) ? "tooloptions" : "advanced"
      selectedIndex = 0
    }
  }

  function sectionField(section) {
    if (section.indexOf("adv:") === 0) return fieldByKey(section.substring(4))
    if (section.indexOf("tool:") === 0) return toolFieldByKey(section.substring(5))
    return null
  }

  function sectionCount(section) {
    if (section === "recent") return recent.length
    if (section === "quality") return qualityOptions.length
    if (section === "output") return locationOptions.length
    if (section === "folder" || section === "advanced" || section === "resetall"
        || section === "tooloptions" || section === "toolresetall") return 1
    var f = sectionField(section)
    if (f) return isChips(f) ? (f.choices || []).length : 1
    return keyOptions.length
  }

  function landingIndex(section) {
    if (section === "recent") return 0
    if (section === "quality") {
      for (var i = 0; i < qualityOptions.length; i++) if (qualityOptions[i].id === quality) return i
      return 0
    }
    if (section === "output") {
      for (var j = 0; j < locationOptions.length; j++) if (locationOptions[j].value === location) return j
      return 0
    }
    var f = sectionField(section)
    if (f) return isChips(f) ? choiceIndex(f, effectiveValue(f)) : 0
    if (section === "folder" || section === "advanced" || section === "resetall"
        || section === "tooloptions" || section === "toolresetall") return 0
    return Math.max(0, keyOptions.indexOf(keys[section]))
  }

  function cursorAt(section, index) {
    return root.cursorActive && root.focusSection === section && root.selectedIndex === index
  }

  function setCursor(section, index) {
    cursorActive = true
    focusSection = section
    selectedIndex = index
  }

  function moveCursor(dx, dy) {
    cursorActive = true
    if (dy !== 0) {
      var next = Math.max(0, Math.min(sections.length - 1, sections.indexOf(focusSection) + dy))
      if (sections[next] === "recent" && recent.length === 0) return
      if (sections[next] !== focusSection) {
        focusSection = sections[next]
        selectedIndex = landingIndex(focusSection)
      }
      return
    }
    var f = sectionField(focusSection)
    if (f && !isChips(f)) {
      if (f.type === "integer") stepField(f, dx)
      else if (f.type === "boolean") setField(f, dx > 0)
      else cycleField(f, dx)
      return
    }
    var count = sectionCount(focusSection)
    if (count > 0) selectedIndex = Math.max(0, Math.min(count - 1, selectedIndex + dx))
  }

  function chooseKey(wheel, key) {
    if (!peel || usedElsewhere(wheel, key)) return
    peel.setKey(wheel, key)
  }

  function openItem(item) {
    if (!item || item.state !== "done" || !item.outputs || item.outputs.length === 0) return
    Quickshell.execDetached(["xdg-open", dirname(item.outputs[0])])
    root.close()
  }

  function activateCursor() {
    var s = focusSection
    var f = sectionField(s)
    if (s === "recent") {
      openItem(recent[selectedIndex])
    } else if (s === "quality") {
      if (peel && selectedIndex < qualityOptions.length) peel.setConfig("quality", qualityOptions[selectedIndex].id)
    } else if (s === "output") {
      if (selectedIndex < locationOptions.length) chooseLocation(locationOptions[selectedIndex].value)
    } else if (s === "folder") {
      chooseFolder()
    } else if (s === "advanced") {
      advancedOpen = !advancedOpen
    } else if (s === "resetall") {
      resetAll()
    } else if (s === "tooloptions") {
      toolOptionsOpen = !toolOptionsOpen
    } else if (s === "toolresetall") {
      resetAllTools()
    } else if (f) {
      if (isChips(f)) setField(f, f.choices[selectedIndex].value)
      else if (f.type === "boolean") setField(f, !effectiveValue(f))
      else if (f.type === "integer") resetField(f)
      else cycleField(f, 1)
    } else if (selectedIndex >= 0 && selectedIndex < keyOptions.length) {
      chooseKey(focusSection, keyOptions[selectedIndex])
    }
  }

  function scrollItemIntoView(item) {
    if (!panelFlick || !item) return
    Qt.callLater(function() {
      if (!item) return
      var margin = Style.space(6)
      var top = item.mapToItem(panelFlick.contentItem, 0, 0).y
      var bottom = top + item.height
      var maxY = Math.max(0, panelFlick.contentHeight - panelFlick.height)
      if (top < panelFlick.contentY + margin) panelFlick.contentY = Math.max(0, top - margin)
      else if (bottom > panelFlick.contentY + panelFlick.height - margin)
        panelFlick.contentY = Math.min(maxY, bottom + margin - panelFlick.height)
    })
  }

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  onOpenedChanged: {
    if (!opened) return
    cursorActive = false
    focusSection = "convert"
    selectedIndex = landingIndex("convert")
    Qt.callLater(function() { keyCatcher.forceActiveFocus() })
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.iconGlyph
    labelText: root.busy && !vertical ? root.percentText : ""
    slotSize: Style.bar.iconSlot * (root.busy && !vertical ? 2 : 1)
    foreground: root.barForeground
    dimmed: !root.peel
    tooltipText: root.barTooltip
    onPressed: function(buttonCode) { root.toggle() }
  }

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    focusTarget: keyCatcher
    contentWidth: panel.fittedContentWidth(Style.space(440))
    contentHeight: panel.fittedContentHeight(column.implicitHeight, Style.space(560))

    PanelKeyCatcher {
      id: keyCatcher
      anchors.fill: parent
      onMoveRequested: function(dx, dy) {
        if (!root.cursorActive) {
          root.cursorActive = true
          return
        }
        root.moveCursor(dx, dy)
      }
      onActivateRequested: { if (root.cursorActive) root.activateCursor() }
      onCloseRequested: root.close()
      onTabRequested: function(direction) { root.switchPanel(direction) }

      Flickable {
        id: panelFlick
        anchors.fill: parent
        contentWidth: width
        contentHeight: column.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick
        interactive: contentHeight > height
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

      Column {
        id: column
        x: 1
        width: panelFlick.width - 2
        spacing: Style.space(12)

        // ---------- Hero ----------
        PanelHero {
          id: hero
          width: parent.width
          title: "Peel"
          meta: root.heroMeta
          foreground: root.foreground
          fontFamily: root.fontFamily
          iconOpacity: root.peel ? 1.0 : 0.5
          iconComponent: Component {
            Text {
              textFormat: Text.PlainText
              text: root.iconGlyph
              color: root.peel ? root.foreground : root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.display
            }
          }
        }

        Rectangle {
          visible: root.busy
          width: parent.width
          height: Style.space(6)
          radius: height / 2
          color: Util.alpha(root.foreground, 0.15)

          Rectangle {
            anchors.left: parent.left
            width: parent.width * Math.max(0, Math.min(100, root.activePct)) / 100
            height: parent.height
            radius: parent.radius
            color: root.foreground
            Behavior on width { NumberAnimation { duration: Style.duration(150); easing.type: Easing.Bezier; easing.bezierCurve: Style.easeOut } }
          }
        }

        ErrorText {
          visible: root.bindsError !== ""
          text: strings.t("panel.bindsFailed.detail").arg(root.bindsError)
        }

        // ---------- Keys ----------
        PanelSeparator {
          visible: root.peel !== null
          foreground: root.foreground
        }

        Repeater {
          model: root.peel ? root.wheels : []

          Column {
            id: wheelGroup
            required property var modelData
            width: column.width
            spacing: Style.space(8)
            readonly property string wheel: modelData.id

            PanelSectionHeader {
              width: parent.width
              horizontalAlignment: Text.AlignLeft
              text: strings.t("panel.key." + wheelGroup.wheel)
              foreground: root.foreground
              fontFamily: root.fontFamily
            }

            Flow {
              width: parent.width
              spacing: Style.space(6)

              Repeater {
                model: root.keyOptions

                Button {
                  required property var modelData
                  required property int index
                  readonly property bool taken: root.usedElsewhere(wheelGroup.wheel, String(modelData))

                  text: root.keyLabel(modelData)
                  fontSize: Style.font.bodySmall
                  foreground: root.foreground
                  fontFamily: root.fontFamily
                  horizontalPadding: Style.spacing.sm
                  verticalPadding: Style.spacing.controlPaddingY
                  bordered: true
                  opacity: taken ? 0.35 : 1.0
                  active: root.keys[wheelGroup.wheel] === String(modelData)
                  hasCursor: root.cursorAt(wheelGroup.wheel, index)
                  onClicked: root.chooseKey(wheelGroup.wheel, String(modelData))
                  onHovered: function(isHovered) {
                    if (isHovered) root.setCursor(wheelGroup.wheel, index)
                  }
                }
              }
            }
          }
        }

        // ---------- Quality ----------
        PanelSeparator {
          visible: root.peel !== null
          foreground: root.foreground
        }

        PanelSectionHeader {
          width: parent.width
          horizontalAlignment: Text.AlignLeft
          visible: root.peel !== null
          text: strings.t("panel.quality")
          foreground: root.foreground
          fontFamily: root.fontFamily
        }

        Flow {
          visible: root.peel !== null
          width: parent.width
          spacing: Style.space(6)

          Repeater {
            model: root.qualityOptions

            Button {
              required property var modelData
              required property int index
              text: strings.t("quality." + modelData.id, String(modelData.label))
              fontSize: Style.font.bodySmall
              foreground: root.foreground
              fontFamily: root.fontFamily
              horizontalPadding: Style.spacing.sm
              verticalPadding: Style.spacing.controlPaddingY
              bordered: true
              active: modelData.id === root.quality
              hasCursor: root.cursorAt("quality", index)
              onClicked: if (root.peel) root.peel.setConfig("quality", modelData.id)
              onHovered: function(isHovered) { if (isHovered) root.setCursor("quality", index) }
            }
          }
        }

        Text {
          visible: root.peel !== null && root.qualityDescription !== ""
          textFormat: Text.PlainText
          width: parent.width
          text: root.qualityDescription
          horizontalAlignment: Text.AlignLeft
          color: root.dim
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
          elide: Text.ElideRight
        }

        // ---------- Save to ----------
        PanelSectionHeader {
          width: parent.width
          horizontalAlignment: Text.AlignLeft
          visible: root.peel !== null && root.locationOptions.length > 0
          text: strings.t("panel.saveTo")
          foreground: root.foreground
          fontFamily: root.fontFamily
        }

        Flow {
          visible: root.peel !== null && root.locationOptions.length > 0
          width: parent.width
          spacing: Style.space(6)

          Repeater {
            model: root.locationOptions

            Button {
              required property var modelData
              required property int index
              text: strings.t("output." + modelData.value, String(modelData.label))
              fontSize: Style.font.bodySmall
              foreground: root.foreground
              fontFamily: root.fontFamily
              horizontalPadding: Style.spacing.sm
              verticalPadding: Style.spacing.controlPaddingY
              bordered: true
              active: modelData.value === root.location
              hasCursor: root.cursorAt("output", index)
              onClicked: root.chooseLocation(modelData.value)
              onHovered: function(isHovered) { if (isHovered) root.setCursor("output", index) }
            }
          }
        }

        CursorSurface {
          id: folderRow
          visible: root.peel !== null && root.folderMode
          width: column.width
          hasCursor: root.cursorAt("folder", 0)
          onHasCursorChanged: if (hasCursor) root.scrollItemIntoView(folderRow)
          foreground: root.foreground
          implicitHeight: folderContent.implicitHeight + Style.spacing.rowPaddingX

          RowLayout {
            id: folderContent
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            anchors.leftMargin: Style.space(10)
            anchors.rightMargin: Style.space(10)
            spacing: Style.space(8)

            Text {
              textFormat: Text.PlainText
              Layout.fillWidth: true
              text: root.folder !== "" ? root.folder : strings.t("panel.folder.none")
              horizontalAlignment: Text.AlignLeft
              color: root.folder !== "" ? root.foreground : root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
              elide: Text.ElideMiddle
            }

            Text {
              textFormat: Text.PlainText
              text: strings.t(folderProc.running ? "panel.folder.choosing" : "panel.folder.choose")
              color: root.peelBlue
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
            }
          }

          MouseArea {
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onEntered: root.setCursor("folder", 0)
            onClicked: root.chooseFolder()
          }
        }

        ErrorText {
          visible: root.configError !== ""
          text: strings.t("panel.notSaved.detail").arg(root.configError)
        }

        // ---------- Advanced ----------
        DisclosureRow {
          visible: root.peel !== null && root.advancedFields.length > 0
          width: column.width
          section: "advanced"
          title: strings.t("panel.advanced")
          caption: root.overriddenKeys.length > 0 ? root.counted("panel.customised", root.overriddenKeys.length) : strings.t("panel.advanced.caption")
          expanded: root.advancedOpen
          onActivated: root.advancedOpen = !root.advancedOpen
        }

        Column {
          visible: root.peel !== null && root.advancedOpen
          width: column.width
          spacing: Style.space(6)

          Repeater {
            model: root.advancedOpen ? root.advancedGroups : []

            Column {
              id: advGroup
              required property var modelData
              width: column.width
              spacing: Style.space(4)

              SmallHeader { text: advGroup.modelData.name }

              Repeater {
                model: advGroup.modelData.fields
                FieldRow {
                  required property var modelData
                  field: modelData
                  width: column.width
                }
              }
            }
          }

          ActionRowLite {
            visible: root.overriddenKeys.length > 0
            width: column.width
            section: "resetall"
            title: strings.t(root.resetting === "advanced" ? "panel.resetting" : "panel.advanced.reset")
          }
        }

        // ---------- Tool options ----------
        DisclosureRow {
          visible: root.peel !== null && root.toolFieldsAll.length > 0
          width: column.width
          section: "tooloptions"
          title: strings.t("panel.toolOptions")
          caption: root.toolOverriddenKeys.length > 0 ? root.counted("panel.customised", root.toolOverriddenKeys.length) : strings.t("panel.toolOptions.caption")
          expanded: root.toolOptionsOpen
          onActivated: root.toolOptionsOpen = !root.toolOptionsOpen
        }

        Column {
          visible: root.peel !== null && root.toolOptionsOpen
          width: column.width
          spacing: Style.space(6)

          Repeater {
            model: root.toolOptionsOpen ? root.toolGroups : []

            Column {
              id: toolGroup
              required property var modelData
              width: column.width
              spacing: Style.space(4)

              SmallHeader { text: toolGroup.modelData.name }

              Repeater {
                model: toolGroup.modelData.fields
                FieldRow {
                  required property var modelData
                  field: modelData
                  width: column.width
                }
              }
            }
          }

          ActionRowLite {
            visible: root.toolOverriddenKeys.length > 0
            width: column.width
            section: "toolresetall"
            title: strings.t(root.resetting === "tools" ? "panel.resetting" : "panel.toolOptions.reset")
            tools: true
          }
        }

        // ---------- Recent ----------
        PanelSeparator {
          visible: root.peel !== null
          foreground: root.foreground
        }

        PanelSectionHeader {
          width: parent.width
          horizontalAlignment: Text.AlignLeft
          visible: root.peel !== null
          text: strings.t("panel.recent")
          foreground: root.foreground
          fontFamily: root.fontFamily
        }

        Text {
          visible: root.peel !== null && root.recent.length === 0
          textFormat: Text.PlainText
          width: parent.width
          text: strings.t("panel.recent.empty")
          horizontalAlignment: Text.AlignLeft
          color: root.dim
          font.family: root.fontFamily
          font.pixelSize: Style.font.bodySmall
        }

        Column {
          width: parent.width
          spacing: Style.space(6)

          Repeater {
            model: root.recent

            CursorSurface {
              id: recentRow
              required property var modelData
              required property int index
              readonly property bool failed: modelData.state === "failed"
              width: column.width
              hasCursor: root.cursorAt("recent", index)
              foreground: root.foreground
              implicitHeight: recentContent.implicitHeight + Style.spacing.rowPaddingX

              ColumnLayout {
                id: recentContent
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: Style.space(10)
                anchors.rightMargin: Style.space(10)
                spacing: Style.space(1)

                Text {
                  textFormat: Text.PlainText
                  Layout.fillWidth: true
                  text: root.jobText(recentRow.modelData)
                  horizontalAlignment: Text.AlignLeft
                  color: recentRow.failed ? root.urgent : root.foreground
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.body
                  elide: Text.ElideRight
                }

                Text {
                  textFormat: Text.PlainText
                  Layout.fillWidth: true
                  text: recentRow.failed
                    ? (recentRow.modelData.error || strings.t("job.failed"))
                    : (recentRow.modelData.outputs && recentRow.modelData.outputs.length
                        ? root.basename(recentRow.modelData.outputs[0]) : "")
                  visible: text !== ""
                  horizontalAlignment: Text.AlignLeft
                  color: recentRow.failed ? root.urgent : root.dim
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.caption
                  elide: Text.ElideMiddle
                }

                // Why the file is not where the settings say, for example.
                Text {
                  textFormat: Text.PlainText
                  Layout.fillWidth: true
                  text: recentRow.modelData.warning || ""
                  visible: text !== ""
                  horizontalAlignment: Text.AlignLeft
                  color: root.dim
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.caption
                  wrapMode: Text.Wrap
                  maximumLineCount: 3
                  elide: Text.ElideRight
                }
              }

              MouseArea {
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: recentRow.failed ? Qt.ArrowCursor : Qt.PointingHandCursor
                onEntered: root.setCursor("recent", recentRow.index)
                onClicked: root.openItem(recentRow.modelData)
              }
            }
          }
        }
      }
      }
    }
  }

  component ErrorText: Text {
    width: parent.width
    horizontalAlignment: Text.AlignLeft
    textFormat: Text.PlainText
    color: root.urgent
    font.family: root.fontFamily
    font.pixelSize: Style.font.bodySmall
    wrapMode: Text.WordWrap
  }

  // Dim, uppercase-free label for small headings inside a settings block.
  component SmallHeader: Text {
    width: parent.width
    horizontalAlignment: Text.AlignLeft
    textFormat: Text.PlainText
    color: root.dim
    font.family: root.fontFamily
    font.pixelSize: Style.font.caption
    font.bold: true
    topPadding: Style.space(4)
  }

  // Small clickable glyph (stepper arrows, reset).
  component GlyphButton: Text {
    id: glyphButton
    signal clicked()
    property bool enabledLook: true
    textFormat: Text.PlainText
    color: root.foreground
    opacity: enabledLook ? (glyphMouse.containsMouse ? 1.0 : 0.75) : 0.25
    font.family: root.fontFamily
    font.pixelSize: Style.font.body
    leftPadding: Style.space(4)
    rightPadding: Style.space(4)
    MouseArea {
      id: glyphMouse
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onClicked: if (glyphButton.enabledLook) glyphButton.clicked()
    }
  }

  // Disclosure row: chevron, title, caption.
  component DisclosureRow: CursorSurface {
    id: disc
    property string section: ""
    property string title: ""
    property string caption: ""
    property bool expanded: false
    signal activated()

    hasCursor: root.cursorAt(disc.section, 0)
    onHasCursorChanged: if (disc.hasCursor) root.scrollItemIntoView(disc)
    foreground: root.foreground
    implicitHeight: discContent.implicitHeight + Style.spacing.rowPaddingX

    RowLayout {
      id: discContent
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      anchors.leftMargin: Style.space(10)
      anchors.rightMargin: Style.space(10)
      spacing: Style.space(8)

      Text {
        textFormat: Text.PlainText
        text: disc.expanded ? "▾" : (Commons.I18n.rightToLeft ? "◂" : "▸")
        color: root.foreground
        font.family: root.fontFamily
        font.pixelSize: Style.font.body
      }
      Text {
        textFormat: Text.PlainText
        text: disc.title
        color: root.foreground
        font.family: root.fontFamily
        font.pixelSize: Style.font.body
      }
      Text {
        textFormat: Text.PlainText
        Layout.fillWidth: true
        text: disc.caption
        horizontalAlignment: Text.AlignLeft
        color: root.dim
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        elide: Text.ElideRight
      }
    }

    MouseArea {
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onEntered: root.setCursor(disc.section, 0)
      onClicked: disc.activated()
    }
  }

  // One advanced field: label left, control right, reset when overridden, and
  // its description below. Chips too wide to stand beside the label wrap below it.
  component FieldRow: CursorSurface {
    id: fr
    required property var field
    readonly property string section: (root.isTool(field) ? "tool:" : "adv:") + field.key
    readonly property bool overridden: root.isOverridden(field)
    readonly property var value: root.effectiveValue(field)
    readonly property color valueColor: overridden ? root.peelBlue : root.dim
    readonly property bool chips: root.isChips(field)
    // All chips on one line: measured, since their text depends on the language.
    readonly property real chipsLine: {
      var total = 0
      for (var i = 0; i < chipRepeater.count; i++) {
        var chip = chipRepeater.itemAt(i)
        if (chip) total += chip.implicitWidth + (i > 0 ? chipFlow.spacing : 0)
      }
      return Math.ceil(total)
    }
    readonly property bool chipsBelow: chips
      && frLabel.implicitWidth + chipsLine + frReset.implicitWidth + 2 * frGrid.columnSpacing > frGrid.width

    hasCursor: root.focusSection === section && root.cursorActive
    onHasCursorChanged: if (fr.hasCursor) root.scrollItemIntoView(fr)
    foreground: root.foreground
    implicitHeight: frGrid.implicitHeight + Style.spacing.rowPaddingX

    GridLayout {
      id: frGrid
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      anchors.leftMargin: Style.space(10)
      anchors.rightMargin: Style.space(8)
      columns: 3
      columnSpacing: Style.space(6)
      rowSpacing: Style.space(4)

      Text {
        id: frLabel
        textFormat: Text.PlainText
        Layout.row: 0
        Layout.column: 0
        Layout.columnSpan: fr.chipsBelow ? 2 : 1
        Layout.fillWidth: true
        text: Labels.fieldLabel(strings, fr.field)
        horizontalAlignment: Text.AlignLeft
        color: root.foreground
        font.family: root.fontFamily
        font.pixelSize: Style.font.body
        elide: Text.ElideRight
      }

      // enum with few choices (Labels.usesChips)
      Flow {
        id: chipFlow
        visible: fr.chips
        Layout.row: fr.chipsBelow ? 1 : 0
        Layout.column: fr.chipsBelow ? 0 : 1
        Layout.columnSpan: fr.chipsBelow ? 3 : 1
        Layout.fillWidth: fr.chipsBelow
        Layout.preferredWidth: fr.chipsBelow ? frGrid.width : fr.chipsLine
        spacing: Style.space(4)

        Repeater {
          id: chipRepeater
          model: fr.chips ? fr.field.choices : []
          Button {
            required property var modelData
            required property int index
            text: Labels.choiceLabel(strings, fr.field, modelData)
            fontSize: Style.font.bodySmall
            foreground: root.foreground
            fontFamily: root.fontFamily
            horizontalPadding: Style.spacing.sm
            verticalPadding: Style.spacing.controlPaddingY
            bordered: true
            active: String(modelData.value) === String(fr.value)
            hasCursor: root.cursorAt(fr.section, index)
            onClicked: root.setField(fr.field, modelData.value)
            onHovered: function(isHovered) { if (isHovered) root.setCursor(fr.section, index) }
          }
        }
      }

      RowLayout {
        visible: !fr.chips
        Layout.row: 0
        Layout.column: 1
        spacing: Style.space(4)

        // integer stepper
        GlyphButton {
          visible: fr.field.type === "integer"
          text: "−"
          enabledLook: Number(fr.value) > fr.field.min
          onClicked: { root.setCursor(fr.section, 0); root.stepField(fr.field, -1) }
        }
        Text {
          visible: fr.field.type === "integer"
          textFormat: Text.PlainText
          text: root.displayValue(fr.field)
          color: fr.valueColor
          font.family: root.fontFamily
          font.pixelSize: Style.font.body
          horizontalAlignment: Text.AlignHCenter
          Layout.minimumWidth: Style.space(44)
        }
        GlyphButton {
          visible: fr.field.type === "integer"
          text: "+"
          enabledLook: Number(fr.value) < fr.field.max
          onClicked: { root.setCursor(fr.section, 0); root.stepField(fr.field, 1) }
        }

        // enum with more: cycle
        GlyphButton {
          visible: root.isCycle(fr.field)
          text: Commons.I18n.rightToLeft ? "▸" : "◂"
          onClicked: { root.setCursor(fr.section, 0); root.cycleField(fr.field, -1) }
        }
        Text {
          visible: root.isCycle(fr.field)
          textFormat: Text.PlainText
          text: root.displayValue(fr.field)
          color: fr.valueColor
          font.family: root.fontFamily
          font.pixelSize: Style.font.body
          horizontalAlignment: Text.AlignHCenter
          Layout.minimumWidth: Style.space(60)
        }
        GlyphButton {
          visible: root.isCycle(fr.field)
          text: Commons.I18n.rightToLeft ? "◂" : "▸"
          onClicked: { root.setCursor(fr.section, 0); root.cycleField(fr.field, 1) }
        }

        // boolean
        ToggleSwitch {
          visible: fr.field.type === "boolean"
          checked: fr.value === true
          interactive: false
          foreground: root.foreground
          opacity: fr.overridden ? 1.0 : 0.6
        }
      }

      // reset (keeps its width so rows line up)
      GlyphButton {
        id: frReset
        Layout.row: 0
        Layout.column: 2
        text: "↺"
        opacity: fr.overridden ? 0.9 : 0.0
        enabledLook: fr.overridden
        color: root.peelBlue
        onClicked: root.resetField(fr.field)
      }

      Text {
        visible: text !== ""
        textFormat: Text.PlainText
        Layout.row: 2
        Layout.column: 0
        Layout.columnSpan: 3
        Layout.fillWidth: true
        text: Labels.fieldDescription(strings, fr.field)
        horizontalAlignment: Text.AlignLeft
        color: root.dim
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        wrapMode: Text.WordWrap
      }
    }

    MouseArea {
      anchors.fill: parent
      z: -1
      hoverEnabled: true
      onEntered: root.setCursor(fr.section, fr.chips ? root.landingIndex(fr.section) : 0)
      onClicked: {
        if (fr.field.type === "boolean") root.setField(fr.field, !fr.value)
      }
    }
  }

  component ActionRowLite: CursorSurface {
    id: arl
    property string section: ""
    property string title: ""
    property bool tools: false
    hasCursor: root.cursorAt(arl.section, 0)
    onHasCursorChanged: if (arl.hasCursor) root.scrollItemIntoView(arl)
    foreground: root.foreground
    implicitHeight: arlText.implicitHeight + Style.spacing.rowPaddingX
    Text {
      id: arlText
      anchors.verticalCenter: parent.verticalCenter
      anchors.left: parent.left
      anchors.leftMargin: Style.space(10)
      textFormat: Text.PlainText
      text: "↺  " + arl.title
      color: root.peelBlue
      font.family: root.fontFamily
      font.pixelSize: Style.font.body
    }
    MouseArea {
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onEntered: root.setCursor(arl.section, 0)
      onClicked: arl.tools ? root.resetAllTools() : root.resetAll()
    }
  }
}
