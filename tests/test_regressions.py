"""Regression tests written from the agreed behaviour, not from the code.

Real ffmpeg, ImageMagick and qpdf; fake notify-send and hyprctl on PATH.
"""

import html
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PEEL, TOOL, BINDS = (ROOT / "bin" / n for n in ("peel", "peel-tool", "peel-binds"))

RECORD_ARGV = """#!{python}
import json, os, sys
with open(os.environ["RECORD"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
"""

# Lists every bind the last eval made, with the modifier's own bit in modmask
# (the way Hyprland 0.57 does) when OWN_MODMASK is set.
FAKE_HYPRCTL = r"""#!{python}
import json, os, re, sys
log, args = os.environ["RECORD"], sys.argv[1:]
if args[:1] == ["eval"]:
    with open(log, "a") as f:
        f.write(json.dumps(args[1]) + "\n")
elif args == ["-j", "binds"]:
    lua = json.loads(open(log).read().splitlines()[-1]) if os.path.exists(log) else ""
    bits = {{"Shift": 1, "Control": 4, "Alt": 8, "Super": 64}} if os.environ.get("OWN_MODMASK") else {{}}
    print(json.dumps([{{"key": k, "modmask": bits.get(k.split("_")[0], 0), "non_consuming": True}}
                      for k in re.findall(r'hl\.bind\("([^"]+)"', lua)]))
"""


def have(*programs):
    return all(shutil.which(p) for p in programs)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="peel-regress-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.dir, self.bin = self.tmp / "work", self.tmp / "bin"
        self.dir.mkdir()
        self.bin.mkdir()
        self.record = self.tmp / "record"
        self.fake("notify-send", RECORD_ARGV)
        self.env = dict(os.environ, XDG_CONFIG_HOME=str(self.tmp / "config"), RECORD=str(self.record),
                        PATH=f"{self.bin}:{os.environ['PATH']}")
        self.env.pop("PEEL_BIN", None)

    def fake(self, name, text):
        path = self.bin / name
        path.write_text(text.format(python=sys.executable))
        path.chmod(path.stat().st_mode | stat.S_IXUSR)

    def run_cmd(self, *args, **env):
        return subprocess.run([str(a) for a in args], capture_output=True, text=True, timeout=300,
                              env={**self.env, **env}, cwd=self.dir)

    def recorded(self):
        return [json.loads(l) for l in self.record.read_text().splitlines()] if self.record.exists() else []

    def names(self):
        return sorted(p.name for p in self.dir.iterdir())  # dot files (.peel-*) included


@unittest.skipUnless(have("ffmpeg", "ffprobe"), "ffmpeg required")
class VideoResize(Base):
    def size(self, path):
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream=width,height", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
        return tuple(int(n) for n in re.findall(r"\d+", out.stdout)[:2])

    def test_scale_is_the_scale_asked_for(self):
        src = self.dir / "clip.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
                        "testsrc=size=320x240:rate=5:duration=1", "-pix_fmt", "yuv420p", str(src)], check=True)
        for scale, size, suffix in ((25, (80, 60), "25%"), (50, (160, 120), "half"), (75, (240, 180), "75%")):
            with self.subTest(scale=scale):
                proc = self.run_cmd(TOOL, "run", "--tool", "resize-half", "--opt", f"resize-half.scale={scale}", "--", src)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                out = Path(proc.stdout.strip())
                self.assertEqual(self.size(out), size)
                self.assertEqual(out.name, f"clip ({suffix}).mp4")


@unittest.skipUnless(have("qpdf", "magick"), "qpdf and ImageMagick required")
class EmptyPageSelection(Base):
    """"even" selects nothing in a PDF of one page: an error, never a no-op or a broken file."""

    def setUp(self):
        super().setUp()
        self.one, self.two = self.dir / "one.pdf", self.dir / "two.pdf"
        for path in (self.one, self.two):
            subprocess.run(["magick", "-size", "40x40", "xc:red", f"PDF:{path}"], check=True)

    def refused(self, tool, opts, files, names_file=False):
        args = ["--tool", tool, *(a for o in opts for a in ("--opt", o)), "--", *files]
        before = self.names()
        proc = self.run_cmd(TOOL, "run", *args)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(self.names(), before, "an output or temp file was left")
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("even", proc.stderr)
        self.assertRegex(proc.stderr, r"\b1 page\b")
        self.assertNotRegex(proc.stderr, r"(?i)qpdf")  # Peel's own words, not the program's
        check = json.loads(self.run_cmd(TOOL, "check", "--json", *args).stdout)
        self.assertFalse(check["ok"])
        self.assertIn("even", check["error"])
        if names_file:
            self.assertIn(names_file, proc.stderr)
            self.assertIn(names_file, check["error"])

    def test_split_modes(self):
        for mode in ("each", "every", "parts", "ranges", "extract", "remove"):
            with self.subTest(mode=mode):
                self.refused("split-pdf", [f"split-pdf.mode={mode}", "split-pdf.pages=even"], [self.one])

    def test_one_empty_range_among_others(self):
        self.refused("split-pdf", ["split-pdf.mode=ranges", "split-pdf.pages=1, even"], [self.one])

    def test_split_into_a_folder(self):
        self.refused("split-pdf", ["split-pdf.pages=even", "split-pdf.folder=true"], [self.one])

    def test_rotate(self):
        self.refused("rotate", ["rotate.pages=even"], [self.one])

    def test_merge_names_the_file(self):
        for mode in ("append", "insert"):
            with self.subTest(mode=mode):
                self.refused("merge-pdf", [f"merge-pdf.mode={mode}", "merge-pdf.pages.2=even"],
                             [self.one, self.two], names_file="two.pdf")
        self.refused("merge-pdf", ["merge-pdf.mode=insert", "merge-pdf.pages.1=even"],
                     [self.one, self.two], names_file="one.pdf")


@unittest.skipUnless(have("magick"), "ImageMagick required")
class NotificationEscaping(Base):
    """The body of a notification is markup, its summary is plain text."""

    NAME = "a\\tb <b>&amp; &lt;i&gt; <img src=x>"

    def assertShows(self, body, text, whole=False):
        """body is escaped markup that reads as text, here and in Omarchy's shell."""
        # notify-send turns backslash escapes in the body into characters first.
        body = re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m[1], m[1]), body)
        self.assertNotRegex(body, r"[<>]|&(?!(amp|lt|gt|quot|apos|#\d+);)")
        # An invisible word joiner may keep a decoded tag from being one again.
        shown = html.unescape(body).replace("\u2060", "")
        (self.assertEqual if whole else self.assertIn)(text, shown)
        # Omarchy decodes up to three times, then puts these tags back
        # (/usr/share/omarchy/shell/plugins/notifications/Markup.js).
        for _ in range(3):
            body = html.unescape(body)
        self.assertNotRegex(body, r"(?i)</?(b|i|u|s|em|strong|br|a)\b[^>]*>")

    def notification(self):
        sent = self.recorded()
        self.assertEqual(len(sent), 1)
        self.record.unlink()
        self.assertEqual(sent[0][-3], "--")
        return sent[0][-2:]

    def picture(self, name):
        path = self.dir / name
        with path.open("wb") as out:
            subprocess.run(["magick", "-size", "8x8", "xc:red", "PNG:-"], stdout=out, check=True)
        return path

    def test_file_names(self):
        src = self.picture(self.NAME + ".png")
        self.assertEqual(self.run_cmd(PEEL, "convert", "--to", "bmp", "--notify", "--", src).returncode, 0)
        summary, body = self.notification()
        self.assertEqual(summary, "Converted to BMP")
        self.assertShows(body, self.NAME + ".bmp", whole=True)
        self.assertEqual(self.run_cmd(TOOL, "run", "--tool", "rotate", "--notify", "--", src).returncode, 0)
        _, body = self.notification()
        self.assertShows(body, self.NAME + " (rotated).png", whole=True)

    def test_folder_names(self):
        folder = self.dir / self.NAME
        folder.mkdir()
        files = [self.picture(f"{self.NAME}/{n}.png") for n in "ab"]
        for args in ([PEEL, "convert", "--to", "bmp"], [TOOL, "run", "--tool", "rotate"]):
            self.assertEqual(self.run_cmd(*args, "--notify", "--", *files).returncode, 0)
            _, body = self.notification()
            self.assertShows(body, self.NAME)

    def test_errors(self):
        missing = self.dir / (self.NAME + ".png")
        good = self.picture("good.png")
        for args in ([PEEL, "convert", "--to", "bmp"], [TOOL, "run", "--tool", "rotate"]):
            for files in ([missing], [good, missing]):  # all failed, some failed
                self.assertEqual(self.run_cmd(*args, "--notify", "--", *files).returncode, 1)
                summary, body = self.notification()
                self.assertShows(body, self.NAME)
                self.assertNotIn("&lt;", summary)

    def test_plain_output_is_not_escaped(self):
        src = self.picture(self.NAME + ".png")
        proc = self.run_cmd(PEEL, "convert", "--to", "bmp", "--progress", "--notify", "--", src)
        done = [e for e in map(json.loads, proc.stdout.splitlines()) if e["event"] == "done"]
        self.assertEqual(done[0]["output"], str(self.dir / (self.NAME + ".bmp")))


class Binds(Base):
    KEYS = ["Super_L", "Super_R", "Shift_R", "Control_R", "Alt_R"]

    def setUp(self):
        super().setUp()
        self.fake("hyprctl", FAKE_HYPRCTL)

    def keys(self, **keys):
        path = self.tmp / "config" / "peel" / "config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"version": 1, "keys": keys}))
        self.record.unlink(missing_ok=True)

    def test_every_other_modifier(self):
        for key in self.KEYS:
            for own in ("", "1"):  # Hyprland before 0.57, and since
                with self.subTest(key=key, own_modmask=bool(own)):
                    self.keys(convert=key)
                    proc = self.run_cmd(BINDS, "register", OWN_MODMASK=own)
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    evals = self.recorded()
                    self.assertEqual(len(evals), 1, "the binds were switched off again")
                    self.assertIn(f'hl.bind("{key}", hl.dsp.event("peel arm convert")', evals[0])

    def test_right_hand_keys_together(self):
        self.keys(convert="Shift_R", tools="Control_R", actions="Alt_R")
        proc = self.run_cmd(BINDS, "register", OWN_MODMASK="1")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["registered"], True)

    def test_all_off_leaves_the_mouse_alone(self):
        self.keys(convert="off", tools="off", actions="off")
        proc = self.run_cmd(BINDS, "register")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for lua in self.recorded():
            self.assertNotIn("hl.bind(", lua)
            self.assertNotIn('want["mouse', lua)  # nor kept from an earlier register

    def test_all_off_retires_earlier_binds(self):
        self.keys(convert="off", tools="off", actions="off")
        self.run_cmd(BINDS, "register")
        self.assertTrue(any("set_enabled(false)" in lua for lua in self.recorded()))


if __name__ == "__main__":
    unittest.main()
