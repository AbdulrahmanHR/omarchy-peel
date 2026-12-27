import json
import os
import shutil
import subprocess
import time

from gi import require_version

require_version("Nautilus", "4.1")

from gi.repository import GObject, Nautilus


PLUGIN_PEEL = os.path.expanduser(
    "~/.config/omarchy/plugins/io.github.abdulrahmanhr.peel/bin/peel"
)
CACHE_SECONDS = 5
TARGETS_TIMEOUT = 3


def find_peel():
    # Plugin install first, then the repo checkout (realpath so a symlinked
    # install still finds ../bin/peel), then whatever is on PATH.
    if os.access(PLUGIN_PEEL, os.X_OK):
        return PLUGIN_PEEL
    here = os.path.dirname(os.path.realpath(__file__))
    repo = os.path.join(here, "..", "bin", "peel")
    if os.path.isfile(repo) and os.access(repo, os.X_OK):
        return os.path.normpath(repo)
    return shutil.which("peel")


def known_file(peel, path, mime):
    # Whether peel's registry lists this file's extension or type.
    try:
        registry = os.path.join(os.path.dirname(os.path.realpath(peel)), "..", "registry", "formats.json")
        with open(registry, encoding="utf-8") as fh:
            formats = json.load(fh)["formats"]
    except (OSError, ValueError, KeyError):
        return False
    name = os.path.basename(path).lower()
    return any(
        name.endswith("." + ext)
        for key, fmt in formats.items()
        for ext in [key, *fmt.get("aliases", [])]
    ) or any(mime in fmt.get("mime", []) for fmt in formats.values())


class PeelAction(GObject.GObject, Nautilus.MenuProvider):
    def __init__(self):
        super().__init__()
        self._cache = {}  # key -> (expires_at, paths, [{"ext", "label"}, ...])

    def _selected_paths(self, files):
        # {path: type} of the local regular files: folders, remote files,
        # sockets and files that are gone are left out.
        paths = {}
        for file in files:
            if file.get_uri_scheme() != "file" or file.is_directory():
                continue
            location = file.get_location()
            path = location.get_path() if location else None
            if path and os.path.isfile(path):
                paths[path] = file.get_mime_type()
        return paths

    def _ask(self, peel, paths):
        # What every one of paths can become; None when peel refuses one.
        targets = []
        result = subprocess.run(
            [peel, "targets", "--json", "--", *paths],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=TARGETS_TIMEOUT,
        )
        if result.returncode != 0:
            return None
        for t in json.loads(result.stdout).get("convert", []):
            if t.get("ext") and t.get("label"):
                targets.append({"ext": t["ext"], "label": t["label"]})
        return targets

    def _targets(self, peel, selected):
        # (paths to convert, their common targets); cached briefly so
        # reopening the menu does not respawn peel.
        paths = list(selected)
        try:
            key = tuple((p, os.stat(p).st_mtime_ns) for p in paths)
        except OSError:
            return [], []
        now = time.monotonic()
        hit = self._cache.get(key)
        if hit and hit[0] > now:
            return hit[1], hit[2]

        try:
            targets = self._ask(peel, paths)
            if targets is None:
                # One unsupported file must not hide the menu for the rest.
                known = [p for p in paths if known_file(peel, p, selected[p])]
                if known and len(known) < len(paths):
                    paths = known
                    targets = self._ask(peel, paths)
        except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
            targets = None
        targets = targets or []

        self._cache = {k: v for k, v in self._cache.items() if v[0] > now}
        self._cache[key] = (now + CACHE_SECONDS, paths, targets)
        return paths, targets

    def _on_activate(self, _menu, peel, ext, paths):
        paths = [p for p in paths if os.path.isfile(p)]  # some may be gone by now
        if not paths:
            return
        # Detached so Nautilus never blocks; peel sends its own notification.
        subprocess.Popen(
            [peel, "convert", "--to", ext, "--notify", "--", *paths],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

    def get_file_items(self, *args):
        files = args[0] if len(args) == 1 else args[1]
        peel = find_peel()
        if not peel:
            return []

        selected = self._selected_paths(files)
        if not selected:
            return []

        paths, targets = self._targets(peel, selected)
        if not targets:
            return []

        # Say so when part of the selection will not be converted.
        all_of_them = len(paths) == len(files)

        top = Nautilus.MenuItem(
            name="PeelNautilus::convert",
            label="Convert to" if all_of_them else f"Convert {len(paths)} of {len(files)} to",
            icon="document-save-as",
        )
        submenu = Nautilus.Menu()
        top.set_submenu(submenu)
        for t in targets:
            item = Nautilus.MenuItem(
                name=f"PeelNautilus::convert_{t['ext']}",
                label=t["label"],
            )
            item.connect("activate", self._on_activate, peel, t["ext"], paths)
            submenu.append_item(item)
        return [top]
