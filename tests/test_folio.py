"""Tests for folio/, Peel's right-click menu in the Folio file manager.

Manifest rules: /usr/share/doc/folio/plugins.md. The menu command runs against
fake peel programs that record their arguments, so nothing is converted.
"""

import ast
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLIO = ROOT / "folio"
MENU = FOLIO / "peel-menu"
MANIFEST = json.loads((FOLIO / "manifest.json").read_text())
ACTIONS = MANIFEST["actions"]
REGISTRY = json.loads((ROOT / "registry" / "formats.json").read_text())
HOSTILE = ["-rf.png", "a b.png", "it's \"quoted\".png", "$(touch PWNED).png", "%1 %2.png", "line\nbreak.png", "<b>.png"]

FAKE = """#!{python}
import json, os, sys, time
record = os.environ["RECORD"]
with open(record, "w") as f:
    json.dump(sys.argv, f)
if os.environ.get("FAKE_WAIT"):
    import signal
    signal.signal(signal.SIGTERM, lambda *a: (open(record + ".term", "w").close(), sys.exit(143)))
    open(record + ".ready", "w").close()
    time.sleep(30)
sys.stdout.write(os.environ.get("FAKE_OUT", ""))
sys.stderr.write(os.environ.get("FAKE_ERR", ""))
sys.exit(int(os.environ.get("FAKE_CODE", "0")))
"""


def events(*items, ok=1, failed=0, skipped=0):
    return "".join(json.dumps(e) + "\n" for e in
                   [*items, {"event": "finished", "ok": ok, "failed": failed, "skipped": skipped}])


def done(*outputs):
    return {"event": "done", "index": 0, "file": "/x", "output": outputs[0], "outputs": list(outputs)}


class ManifestTests(unittest.TestCase):
    def test_shape(self):
        self.assertEqual(MANIFEST["folio"], 1)
        ids = [a["id"] for a in ACTIONS]
        self.assertEqual(len(ids), len(set(ids)))
        for action in ACTIONS:
            with self.subTest(action["id"]):
                self.assertTrue(action["label"])
                self.assertTrue(action["types"])
                self.assertIs(action["files"], True, "folders cannot be converted")
                self.assertEqual(action.get("menu", "main"), "main")
                self.assertNotIn("detach", action)  # Folio must show the result
                self.assertIn(action["command"][1:], (["convert"], ["tool"]))
                targets = [t["id"] for t in action["targets"]]
                self.assertTrue(targets)
                self.assertEqual(len(targets), len(set(targets)))
                self.assertTrue(all(t["name"] for t in action["targets"]))

    def test_files_are_ones_folio_trusts(self):
        for path in [FOLIO, *FOLIO.rglob("*")]:
            self.assertFalse(path.is_symlink(), path)  # Omarchy refuses plugins holding symlinks
            self.assertFalse(path.stat().st_mode & (stat.S_IWGRP | stat.S_IWOTH), path)
        for action in ACTIONS:
            command = action["command"][0]
            self.assertTrue(command.startswith("./"))
            self.assertTrue(os.access(FOLIO / command, os.X_OK), command)

    def test_every_text_is_in_the_english_catalog(self):
        texts = {a[k] for a in ACTIONS for k in ("label", "busy")}
        texts |= {t["name"] for a in ACTIONS for t in a["targets"]}
        catalog = json.loads((FOLIO / "i18n" / "en.json").read_text())
        # Every sentence peel-menu can print: a template, or one ending in a full stop.
        for node in ast.walk(ast.parse(MENU.read_text())):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "say":
                texts |= {c.value for a in node.args for c in ast.walk(a)
                          if isinstance(c, ast.Constant) and isinstance(c.value, str) and re.search(r"%\d|\.$", c.value)}
        texts |= {"Saved %1.", "Saved %1 files.", "Saved %1. Note: %2", "Saved %1 files. Note: %2"}  # built in report()
        self.assertEqual(set(catalog), texts)
        for key, value in catalog.items():
            self.assertEqual(key, value)

    def formats_of(self, action):
        return {k for k, f in REGISTRY["formats"].items() if set(f.get("mime", [])) & set(action["types"])}

    def test_every_offered_format_is_one_peel_can_make(self):
        for action in (a for a in ACTIONS if a["command"][1] == "convert"):
            sources = self.formats_of(action)
            self.assertTrue(sources, action["id"])
            for source in sources:
                fmt = REGISTRY["formats"][source]
                possible = {source}  # its own format: Peel answers "already"
                for kind in (REGISTRY["kinds"][k] for k in fmt["kinds"]):
                    for route in kind.get("routes") or [kind]:
                        if source in route.get("inputs", [source]):
                            possible |= set(route["outputs"])
                offered = {t["id"] for t in action["targets"]}
                self.assertLessEqual(offered, possible, f"{action['id']}: {source}")
                for target in action["targets"]:
                    self.assertEqual(target["name"], REGISTRY["formats"][target["id"]]["label"])

    def test_no_types_that_also_cover_other_files(self):
        # Folio matches the types a type is a kind of: text/plain takes source
        # code and CSV, application/zip takes DOCX, image/* takes SVG.
        for action in ACTIONS:
            for kind in action["types"]:
                self.assertNotIn("*", kind)
                self.assertNotIn(kind, ("text/plain", "application/zip", "application/gzip"))

    def test_tools_are_the_ones_that_ask_nothing(self):
        spec = (ROOT / "bin" / "peel-tool").read_text()
        for action in (a for a in ACTIONS if a["command"][1] == "tool"):
            for target in action["targets"]:
                self.assertIn(f'"{target["id"]}"', spec)
                self.assertNotIn(target["id"], ("merge-pdf", "split-pdf"))


class MenuTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="peel-folio-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = self.tmp / "repo"
        (self.root / "registry").mkdir(parents=True)
        (self.root / "registry" / "formats.json").write_text("{}")
        shutil.copytree(FOLIO, self.root / "folio")
        self.fakes(self.root / "bin")
        self.record = self.tmp / "record"
        (self.tmp / "notify").mkdir()
        spy = self.tmp / "notify" / "notify-send"
        spy.write_text(f"#!/bin/sh\ntouch '{self.tmp}/notified'\n")
        spy.chmod(0o755)

    def fakes(self, folder):
        folder.mkdir(parents=True)
        for name in ("peel", "peel-tool"):
            (folder / name).write_text(FAKE.format(python=sys.executable))
            (folder / name).chmod(0o755)

    def env(self, target="webp", **extra):
        return dict(os.environ, HOME=str(self.tmp / "home"), RECORD=str(self.record), FOLIO_TARGET=target,
                    FOLIO_TARGET_NAME=target.upper(), PATH=f"{self.tmp}/notify:/usr/bin:/bin", **extra)

    def menu(self, verb, *files, menu=None, target="webp", **extra):
        proc = subprocess.run([str(menu or self.root / "folio" / "peel-menu"), verb, *files], capture_output=True,
                              text=True, timeout=30, env=self.env(target, **extra), cwd=self.tmp)
        self.said = json.loads(proc.stdout) if proc.stdout else None
        return proc

    def argv(self):
        return json.loads(self.record.read_text())

    def test_convert_passes_files_as_they_are(self):
        files = [f"/some where/{n}" for n in HOSTILE]
        proc = self.menu("convert", *files, FAKE_OUT=events(done("/o/a.webp")))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.argv(), [str(self.root / "bin" / "peel"), "convert", "--to", "webp", "--progress",
                                       "--", *files])
        self.assertEqual(self.said, {"notice": ["Saved %1.", "a.webp"]})

    def test_tool(self):
        self.menu("tool", "-x.png", target="compress", FAKE_OUT=events(done("/o/a (compressed).png")))
        self.assertEqual(self.argv(), [str(self.root / "bin" / "peel-tool"), "run", "--tool", "compress",
                                       "--progress", "--", "-x.png"])

    def test_several_outputs(self):
        self.menu("convert", "/a", "/b", FAKE_OUT=events(done("/o/1", "/o/2"), done("/o/3"), ok=3))
        self.assertEqual(self.said, {"notice": ["Saved %1 files.", "3"]})

    def test_skipped(self):
        self.menu("convert", "/a", FAKE_OUT=events({"event": "skipped", "index": 0, "file": "/a"}, ok=0, skipped=1))
        self.assertEqual(self.said, {"notice": ["Already %1.", "WEBP"]})
        self.menu("tool", "/a", target="compress", FAKE_OUT=events(
            {"event": "skipped", "index": 0, "file": "/a", "reason": "lossless audio"}, ok=0, skipped=1))
        self.assertEqual(self.said, {"notice": ["Nothing to do: %1", "lossless audio"]})

    def test_errors_are_folio_errors(self):
        bad = {"event": "error", "index": 0, "file": "/d/<b>.png", "message": "no\nluck"}
        proc = self.menu("convert", "/a", FAKE_OUT=events(bad, ok=0, failed=1), FAKE_CODE="1")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(self.said, {"error": ["%1: %2", "<b>.png", "no luck"]})
        self.menu("convert", "/a", "/b", FAKE_OUT=events(bad, bad, ok=0, failed=2), FAKE_CODE="1")
        self.assertEqual(self.said, {"error": ["%1 files failed. %2: %3", "2", "<b>.png", "no luck"]})
        self.menu("convert", "/a", "/b", FAKE_OUT=events(done("/o/1"), bad, failed=1), FAKE_CODE="1")
        self.assertEqual(self.said, {"error": ["Saved %1, failed %2. %3: %4", "1", "1", "<b>.png", "no luck"]})

    def test_peel_dies_without_a_word_on_stdout(self):
        proc = self.menu("convert", "/a", FAKE_OUT="not json\n[1]\n", FAKE_ERR="trace\npeel: it broke\n\n", FAKE_CODE="1")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(self.said, {"error": ["Peel stopped: %1", "peel: it broke"]})
        self.assertIn("trace", proc.stderr)  # Folio's journal

    def test_warning_is_shown_with_the_result(self):
        self.menu("convert", "/a", FAKE_OUT=events({"event": "warning", "message": "beside the originals"}, done("/o/1")))
        self.assertEqual(self.said, {"notice": ["Saved %1. Note: %2", "1", "beside the originals"]})

    def test_never_sends_a_notification(self):
        self.menu("convert", "/a", FAKE_OUT=events(done("/o/1")))
        self.assertNotIn("--notify", self.argv())
        self.assertFalse((self.tmp / "notified").exists())

    def test_name_with_broken_utf8(self):
        proc = self.menu("convert", b"/x/\xff.png", FAKE_OUT=events(done("/x/\udcff.webp")))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.said["notice"][1].encode("utf-8")  # no lone surrogate for Folio's JSON reader

    def test_no_files_or_target(self):
        self.assertEqual(self.menu("convert").returncode, 2)
        self.assertEqual(self.menu("convert", "/a", target="").returncode, 2)
        self.assertFalse(self.record.exists())

    # ---- finding Peel

    def test_linked_folder(self):
        link = self.tmp / "plugins" / "peel"
        link.parent.mkdir()
        link.symlink_to(self.root / "folio")
        self.menu("convert", "/a", menu=link / "peel-menu", FAKE_OUT=events(done("/o/1")))
        self.assertEqual(self.argv()[0], str(self.root / "bin" / "peel"))

    def copied(self):
        copy = self.tmp / "data" / "folio" / "plugins" / "peel"
        shutil.copytree(FOLIO, copy)
        return copy / "peel-menu"

    def test_copied_folder_uses_the_installed_plugin(self):
        installed = self.tmp / "home/.config/omarchy/plugins/io.github.abdulrahmanhr.peel/bin"
        self.fakes(installed)
        self.menu("convert", "/a", menu=self.copied(), FAKE_OUT=events(done("/o/1")))
        self.assertEqual(self.argv()[0], str(installed / "peel"))

    @unittest.skipIf(shutil.which("peel", path="/usr/bin:/bin"), "peel is on the system PATH")
    def test_missing_peel(self):
        proc = self.menu("convert", "/a", menu=self.copied())
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(self.said, {"error": "Peel isn't installed, or its folder has moved."})

    # ---- closing Folio

    @unittest.skipUnless(shutil.which("setpriv"), "setpriv required")
    def test_killed_menu_stops_peel(self):
        # Folio kills the command's whole process group when it closes.
        proc = subprocess.Popen([str(self.root / "folio" / "peel-menu"), "convert", "/a"], stdout=subprocess.DEVNULL,
                                env=self.env(FAKE_WAIT="1"), start_new_session=True)
        ready, term = Path(f"{self.record}.ready"), Path(f"{self.record}.term")
        self.wait_for(ready)
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        self.wait_for(term)

    def wait_for(self, path):
        deadline = time.monotonic() + 10
        while not path.exists():
            self.assertLess(time.monotonic(), deadline, f"{path.name} never came")
            time.sleep(0.02)


if __name__ == "__main__":
    unittest.main()
