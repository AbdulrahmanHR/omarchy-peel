"""Security hardening tests for bin/peel and bin/peel-tool.

    python3 -I -m unittest discover -s tests -p 'test_hardening*' -v
"""

import html
import importlib.machinery
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
import xml.dom.minidom
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PEEL = ROOT / "bin" / "peel"
TOOL = ROOT / "bin" / "peel-tool"


def load(path, name):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def run(script, *args, config):
    return subprocess.run([str(script), *map(str, args)], capture_output=True, text=True, timeout=600,
                          env=dict(os.environ, XDG_CONFIG_HOME=str(config)))


def sh(*argv):
    subprocess.run(argv, check=True, capture_output=True, timeout=120)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="peel-hard-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.config = self.tmp / "config"
        self.config.mkdir()
        self.work = self.tmp / "work"
        self.work.mkdir()

    def listing(self, d):
        return sorted(p.name for p in Path(d).iterdir())

    def png(self, path):
        sh("magick", "-size", "20x20", "gradient:orange-blue", f"PNG:{path}")


class DemuxerTrust(Base):
    def splice_fixture(self):
        sh("ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
           "sine=frequency=440:duration=1", f"file:{self.work / 'secret.wav'}")
        clip = self.work / "clip.mp4"
        clip.write_text("ffconcat version 1.0\nfile secret.wav\n")
        return clip

    def test_peel_refuses_concat_disguised_as_mp4(self):
        clip = self.splice_fixture()
        before = self.listing(self.work)
        proc = run(PEEL, "convert", "--to", "webm", clip, config=self.config)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("unsafe media container", proc.stderr)
        self.assertEqual(self.listing(self.work), before)

    def test_peel_tool_refuses_concat_disguised_as_mp4(self):
        clip = self.splice_fixture()
        before = self.listing(self.work)
        for tool_id in ("compress", "extract-audio", "snapshot", "strip-metadata"):
            proc = run(TOOL, "run", "--tool", tool_id, "--", clip, config=self.config)
            self.assertEqual(proc.returncode, 1, tool_id)
            self.assertIn("unsafe media container", proc.stderr)
        self.assertEqual(self.listing(self.work), before)

    def test_real_media_still_works(self):
        wav = self.work / "ok.wav"
        sh("ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
           "sine=frequency=440:duration=1", f"file:{wav}")
        proc = run(PEEL, "convert", "--to", "mp3", wav, config=self.config)
        self.assertEqual(proc.returncode, 0, proc.stderr)


class ArchiveBomb(Base):
    def setUp(self):
        super().setUp()
        self.peel = load(PEEL, "peel_bomb")

    def make_zip(self, entries, size):
        src = self.work / "bomb.zip"
        with zipfile.ZipFile(src, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            for i in range(entries):
                with z.open(f"f{i}.bin", "w", force_zip64=True) as fh:
                    for _ in range(size // (1 << 20)):
                        fh.write(bytes(1 << 20))
        return src

    def test_too_many_entries(self):
        src = self.make_zip(10, 0)
        self.peel.ARCHIVE_MAX_ENTRIES = 5
        stage = self.work / "stage"
        stage.mkdir()
        with self.assertRaisesRegex(self.peel.PeelError, "too many entries"):
            self.peel.extract_archive(src, "zip", stage)
        self.assertEqual(list(stage.iterdir()), [])

    def test_total_size_over_ratio_limit(self):
        src = self.make_zip(1, 8 << 20)  # ~8 MiB of zeros, a few KiB compressed
        self.peel.ARCHIVE_ALLOWANCE = 1 << 20
        stage = self.work / "stage"
        stage.mkdir()
        with self.assertRaisesRegex(self.peel.PeelError, "would unpack"):
            self.peel.extract_archive(src, "zip", stage)
        self.assertEqual(list(stage.iterdir()), [])

    def test_cli_refuses_real_bomb(self):
        src = self.make_zip(1, 1100 << 20)  # just over the 1 GiB allowance
        self.assertLess(src.stat().st_size, 5 << 20)
        proc = run(PEEL, "convert", "--to", "tar.gz", src, config=self.config)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("would unpack", proc.stderr)
        self.assertEqual(self.listing(self.work), ["bomb.zip"])

    def test_normal_archive_passes(self):
        src = self.make_zip(2, 2 << 20)
        proc = run(PEEL, "convert", "--to", "tar", src, config=self.config)
        self.assertEqual(proc.returncode, 0, proc.stderr)


@unittest.skipUnless(shutil.which("soffice") and shutil.which("bwrap"), "soffice and bwrap needed")
class MacroProfile(Base):
    def test_profile_helper_writes_lockdown(self):
        peel = load(PEEL, "peel_profile")
        profile = self.work / "profile"
        profile.mkdir()
        peel.write_office_profile(profile)
        xcu = (profile / "user" / "registrymodifications.xcu").read_text()
        xml.dom.minidom.parseString(xcu)
        self.assertRegex(xcu, r'MacroSecurityLevel"[^>]*><value>3</value>')
        self.assertRegex(xcu, r'DisableMacrosExecution"[^>]*><value>true</value>')
        self.assertIn("/org.openoffice.Office.Common/Security/Scripting", xcu)

    def test_conversion_seeds_profile(self):
        peel = load(PEEL, "peel_profile2")
        seen = []
        real = peel.write_office_profile
        peel.write_office_profile = lambda profile: (real(profile), seen.append(profile))
        src = self.work / "a.txt"
        src.write_text("hello")
        peel.convert_soffice(src, "txt", "odt", self.work)
        self.assertEqual(len(seen), 1)
        self.assertTrue((seen[0] / "user" / "registrymodifications.xcu").is_file())


@unittest.skipUnless(shutil.which("soffice") and shutil.which("bwrap") and shutil.which("pdfimages"),
                     "soffice, bwrap and poppler needed")
class OfficeLocalFiles(Base):
    """LibreOffice's HTML import embeds any readable local image; the
    sandbox must keep files outside the input from reaching the output."""

    def setUp(self):
        super().setUp()
        self.secret = self.tmp / "secret" / "s.png"
        self.secret.parent.mkdir()
        self.png(self.secret)
        self.url = "file://" + str(self.secret)
        self.docs = self.tmp / "docs"
        self.docs.mkdir()

    def html(self):
        return (f'<html><body background="{self.url}"><p>hello</p>'
                f'<table background="{self.url}"><tr><td>cell</td></tr></table>'
                f'<form><input type=image src="{self.url}"></form></body></html>')

    def pdf_images(self, pdf):
        out = subprocess.run(["pdfimages", "-list", str(pdf)], capture_output=True, text=True, check=True).stdout
        return len(out.strip().splitlines()) - 2

    def convert(self, src, to):
        proc = run(PEEL, "convert", "--to", to, src, config=self.config)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return Path(proc.stdout.strip())

    def test_html_to_pdf_and_odt_leave_local_images_out(self):
        src = self.docs / "page.html"
        src.write_text(self.html())
        self.assertEqual(self.pdf_images(self.convert(src, "pdf")), 0)
        with zipfile.ZipFile(self.convert(src, "odt")) as z:
            self.assertFalse([n for n in z.namelist() if n.startswith("Pictures/")])

    def test_html_behind_other_extensions(self):
        for ext in ("doc", "rtf", "ppt"):
            src = self.docs / f"page.{ext}"
            src.write_text(self.html())
            self.assertEqual(self.pdf_images(self.convert(src, "pdf")), 0, ext)

    def test_docx_altchunk(self):
        src = self.docs / "chunk.docx"
        rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        pkg = "http://schemas.openxmlformats.org/package/2006/relationships"
        with zipfile.ZipFile(src, "w") as z:
            z.writestr("[Content_Types].xml",
                       '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                       '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                       '<Default Extension="xml" ContentType="application/xml"/><Default Extension="html" ContentType="text/html"/>'
                       '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
            z.writestr("_rels/.rels", f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{pkg}">'
                       f'<Relationship Id="rId1" Type="{rel}/officeDocument" Target="word/document.xml"/></Relationships>')
            z.writestr("word/_rels/document.xml.rels", f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{pkg}">'
                       f'<Relationship Id="rIdA" Type="{rel}/aFChunk" Target="chunk.html"/></Relationships>')
            z.writestr("word/document.xml",
                       '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                       f'xmlns:r="{rel}"><w:body><w:p><w:r><w:t>before</w:t></w:r></w:p><w:altChunk r:id="rIdA"/></w:body></w:document>')
            z.writestr("word/chunk.html", self.html())
        self.assertEqual(self.pdf_images(self.convert(src, "pdf")), 0)

    def test_sandbox_binds_only_system_work_and_input(self):
        peel = load(PEEL, "peel_sandbox")
        src = self.docs / "a.txt"
        box = peel.office_sandbox(self.work, src, self.work / "in" / "input.txt")
        self.assertIn("--unshare-all", box)
        self.assertIn("--clearenv", box)
        binds = [box[i + 1] for i, a in enumerate(box) if a in ("--bind", "--ro-bind")]
        home = str(Path.home())
        allowed = {str(self.work), str(src)}
        for path in binds:
            self.assertTrue(path in allowed or not path.startswith(home), path)
            self.assertNotIn(path, ("/", "/home", "/tmp", "/run", home))


class SymlinkedInputs(Base):
    def links(self):
        a, b = self.tmp / "A", self.tmp / "B"
        a.mkdir()
        b.mkdir()
        self.png(b / "real.png")
        (a / "link.png").symlink_to("../B/real.png")
        return a, b

    def test_peel_output_beside_link(self):
        a, b = self.links()
        proc = run(PEEL, "convert", "--to", "webp", a / "link.png", config=self.config)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), str(a / "link.webp"))
        self.assertEqual(self.listing(a), ["link.png", "link.webp"])
        self.assertEqual(self.listing(b), ["real.png"])

    def test_peel_tool_output_beside_link(self):
        a, b = self.links()
        proc = run(TOOL, "run", "--tool", "to-grayscale", "--", a / "link.png", config=self.config)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), str(a / "link (gray).png"))
        self.assertEqual(self.listing(b), ["real.png"])

    def test_dangling_or_directory_link_refused(self):
        (self.work / "dead.png").symlink_to("nowhere.png")
        (self.work / "dir.png").symlink_to(self.tmp)
        for name in ("dead.png", "dir.png"):
            self.assertEqual(run(PEEL, "convert", "--to", "webp", self.work / name,
                                 config=self.config).returncode, 1)


class ToolOutputFolder(Base):
    def setUp(self):
        super().setUp()
        self.src = self.work / "pic.png"
        self.png(self.src)
        self.dest = self.tmp / "dest"
        self.dest.mkdir()

    def set_config(self, location, folder):
        (self.config / "peel").mkdir(exist_ok=True)
        (self.config / "peel" / "config.json").write_text(
            json.dumps({"output": {"location": location, "folder": folder}}))

    def test_folder_is_honoured(self):
        self.set_config("folder", str(self.dest))
        proc = run(TOOL, "run", "--tool", "to-grayscale", "--", self.src, config=self.config)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.listing(self.dest), ["pic (gray).png"])
        self.assertEqual(self.listing(self.work), ["pic.png"])

    def test_merge_goes_to_folder(self):
        self.set_config("folder", str(self.dest))
        pdfs = []
        for n in (1, 2):
            pdf = self.work / f"p{n}.pdf"
            sh("magick", str(self.src), str(pdf))
            pdfs.append(pdf)
        proc = run(TOOL, "run", "--tool", "merge-pdf", "--", *pdfs, config=self.config)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.listing(self.dest), ["p1 (merged).pdf"])
        self.assertEqual(self.listing(self.work), ["p1.pdf", "p2.pdf", "pic.png"])

    def test_missing_folder_stops_before_any_work(self):
        self.set_config("folder", str(self.tmp / "gone"))
        proc = run(TOOL, "run", "--tool", "to-grayscale", "--progress", "--", self.src, self.src,
                   config=self.config)
        self.assertEqual(proc.returncode, 1)
        events = [json.loads(l) for l in proc.stdout.splitlines()]
        self.assertEqual([e["event"] for e in events], ["error", "finished"])
        self.assertIn("is missing or not writable", events[0]["message"])
        self.assertEqual(self.listing(self.work), ["pic.png"])


class NoOtherPlace(Base):
    """A job that cannot use the chosen output folder, or cannot know it, writes nothing."""

    def setUp(self):
        super().setUp()
        self.png(self.work / "a.png")
        for name in ("one.pdf", "two.pdf"):
            sh("magick", str(self.work / "a.png"), str(self.work / name))
        (self.config / "peel").mkdir()
        self.file = self.config / "peel" / "config.json"
        self.before = self.listing(self.work)
        self.locked = self.tmp / "locked"
        self.locked.mkdir(mode=0o555)

    JOBS = ((PEEL, "convert", "--to", "webp", "a.png"), (PEEL, "convert", "--to", "jpg", "one.pdf"),
            (TOOL, "run", "--tool", "rotate", "a.png"), (TOOL, "run", "--tool", "split-pdf", "one.pdf"),
            (TOOL, "run", "--tool", "merge-pdf", "one.pdf", "two.pdf"))

    def refused(self, *words):
        for script, *args in self.JOBS:
            with self.subTest(args=args):
                args = [str(self.work / a) if a.endswith((".png", ".pdf")) else a for a in args]
                proc = run(script, *args, config=self.config)
                self.assertEqual((proc.returncode, proc.stdout), (1, ""))
                self.assertNotIn("Traceback", proc.stderr)
                for word in ("nothing was saved", *words):
                    self.assertIn(word, proc.stderr)
                self.assertEqual(self.listing(self.work), self.before)
        check = json.loads(run(TOOL, "check", "--json", "--tool", "rotate", "--", self.work / "a.png",
                               config=self.config).stdout)
        self.assertFalse(check["ok"])
        self.assertIn("nothing was saved", check["error"])
        told = json.loads(run(PEEL, "config", "--json", config=self.config).stdout)["outputError"]
        self.assertIn("nothing was saved", told)

    def test_folder_that_cannot_be_used(self):
        for folder, word in ((str(self.tmp / "gone"), "missing or not writable"), (str(self.work / "a.png"), "missing"),
                             (str(self.locked), "not writable"), ("", "no output folder is set"),
                             ("relative", "no output folder is set")):
            with self.subTest(folder=folder):
                self.file.write_text(json.dumps({"output": {"location": "folder", "folder": folder}}))
                self.refused(word)

    def test_settings_that_do_not_say(self):
        for text in ("{broken", "[]", '{"output": 1}', '{"output": {"location": "elsewhere"}}'):
            with self.subTest(text=text):
                self.file.write_text(text)
                self.refused("not known")
        self.file.write_bytes(b'{"quality": "\xff"}')
        self.refused("not known")

    def test_settings_link_to_nothing(self):
        self.file.symlink_to(self.tmp / "nowhere.json")
        self.refused("not known")
        self.file.unlink()
        self.file.parent.rmdir()
        self.file.parent.symlink_to(self.tmp / "nowhere")
        self.refused("not known")
        proc = run(PEEL, "config", "set", "output.location", "beside", config=self.config)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("is a link to nothing: repair or remove it", proc.stderr)
        self.file.parent.unlink()
        self.config.rmdir()
        self.config.symlink_to(self.tmp / "nowhere")
        self.refused("not known")

    def test_linked_settings_folder_without_a_file_is_a_first_run(self):
        self.file.parent.rmdir()
        (self.tmp / "dotfiles").mkdir()
        self.file.parent.symlink_to(self.tmp / "dotfiles")
        proc = run(PEEL, "convert", "--to", "webp", "--", self.work / "a.png", config=self.config)
        self.assertEqual((proc.returncode, proc.stderr), (0, ""))

    def test_only_an_explicit_choice_settles_an_unknown_place(self):
        for text in ("{broken", '{"output": {"location": "Folder", "folder": "/x"}}'):
            with self.subTest(text=text):
                self.file.write_text(text)
                for name, value in (("quality", "high"), ("tools.rotate.angle", "180"), ("keys.tools", "off"),
                                    ("output.folder", str(self.tmp))):
                    proc = run(PEEL, "config", "set", name, value, config=self.config)
                    self.assertEqual(proc.returncode, 1, name)
                    self.assertIn("choose where to save", proc.stderr)
                    self.assertEqual(self.file.read_text(), text)
                proc = run(PEEL, "config", "set", "output.location", "beside", config=self.config)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(json.loads(run(PEEL, "config", "--json", config=self.config).stdout)["outputError"], "")

    def test_other_bad_settings_do_not_stop_a_job(self):
        self.file.write_text('{"quality": "best", "advanced": 3}')
        proc = run(PEEL, "convert", "--to", "webp", "--", self.work / "a.png", config=self.config)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((self.work / "a.webp").exists())


class FakePath(Base):
    """Runs peel with a PATH of chosen real programs and fake ones."""

    def setUp(self):
        super().setUp()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()

    def real(self, *names):
        for name in names:
            (self.bin / name).symlink_to(shutil.which(name))

    def fake(self, name, script):
        path = self.bin / name
        path.write_text(script)
        path.chmod(0o755)

    def env(self):
        return dict(os.environ, XDG_CONFIG_HOME=str(self.config), PATH=str(self.bin))

    def peel(self, *args):
        return subprocess.run([str(PEEL), *map(str, args)], capture_output=True, text=True, timeout=60,
                              env=self.env())

    def configure(self, **data):
        (self.config / "peel").mkdir(exist_ok=True)
        (self.config / "peel" / "config.json").write_text(json.dumps(data))

    def convert_fails(self, src, to, *words):
        proc = self.peel("convert", "--to", to, src)
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)
        for word in words:
            self.assertIn(word, proc.stderr)
        self.assertEqual([n for n in self.listing(src.parent) if n.startswith(".")], [])
        return proc

    def targets(self, src):
        return self.peel("targets", src).stdout.split()


class MissingPrograms(FakePath):
    def file(self, name, data=b"x"):
        path = self.work / name
        path.write_bytes(data)
        return path

    def test_7z_and_rar_need_7z(self):
        self.real("python3", "bsdtar")
        for name in ("a.7z", "a.rar"):
            with self.subTest(name=name):
                src = self.file(name)
                self.assertEqual(self.targets(src), [])
                proc = self.convert_fails(src, "zip", "needs 7z (not installed)")
                self.assertNotIn("cannot convert", proc.stderr)
        self.assertEqual(self.targets(self.file("a.tar")), ["zip", "tar.gz"])
        self.convert_fails(self.file("a.tar"), "7z", "needs 7z (not installed)")

    def test_7z_alone_is_not_enough_to_write_zip(self):
        self.real("python3", "7z")
        src = self.file("a.rar")
        self.assertEqual(self.targets(src), ["7z"])
        self.convert_fails(src, "zip", "needs bsdtar (not installed)")

    def test_svg_needs_magick_when_it_is_used(self):
        self.real("python3", "rsvg-convert")
        src = self.file("a.svg", b'<svg xmlns="http://www.w3.org/2000/svg" width="4" height="3"/>')
        self.assertEqual(self.targets(src), ["png", "pdf"])
        self.convert_fails(src, "jpg", "needs magick (not installed)")
        self.convert_fails(src, "webp", "needs magick (not installed)")
        self.assertEqual(self.peel("convert", "--to", "png", src).returncode, 0)
        self.configure(advanced={"image.maxSide": 1280})  # now PNG goes through magick too
        self.assertEqual(self.targets(src), ["pdf"])
        self.convert_fails(src, "png", "needs magick (not installed)")

    def test_every_missing_program_and_alternative_is_named(self):
        self.real("python3")
        self.convert_fails(self.file("a.docx"), "txt", "soffice and bwrap, or pandoc", "not installed")
        self.convert_fails(self.file("a.mp4"), "webm", "ffmpeg and ffprobe")

    def test_impossible_pair_still_says_so(self):
        self.real("python3")
        self.convert_fails(self.file("a.mp3"), "png", "cannot convert MP3 to PNG")
        self.convert_fails(self.file("a.gif"), "mp3", "cannot convert GIF to MP3")

    def test_missing_file_program(self):
        self.real("python3")
        self.convert_fails(self.file("noextension"), "png", "file is not installed")

    def test_programs_that_do_not_start(self):
        self.real("python3", "bsdtar")
        tar = self.work / "a.tar"
        with tarfile.open(tar, "w") as t:
            t.add(PEEL, "peel")
        for name, content in (("systemd-run", "#!/no/such/interpreter\n"), ("systemd-run", "not a program")):
            with self.subTest(content=content):
                self.fake(name, content)
                proc = self.peel("convert", "--to", "zip", "--progress", tar, tar)
                self.assertEqual(proc.returncode, 1)
                self.assertNotIn("Traceback", proc.stderr)
                events = [json.loads(line) for line in proc.stdout.splitlines()]
                self.assertEqual([e["event"] for e in events], ["start", "error"] * 2 + ["finished"])
                self.assertIn("systemd-run", events[1]["message"])
                self.assertEqual(self.listing(self.work), ["a.tar"])
        (self.bin / "systemd-run").unlink()
        (self.bin / "bsdtar").unlink()
        self.fake("bsdtar", "#!/no/such/interpreter\n")
        self.convert_fails(tar, "zip", "bsdtar")

    def test_unreadable_input_is_a_clean_error(self):
        self.real("python3", "magick")
        src = self.file("a.png")
        src.chmod(0)
        if os.access(src, os.R_OK):
            self.skipTest("running as root")
        self.convert_fails(src, "jpg", "Permission denied")


class ReadOnlyArchive(Base):
    def test_no_leftovers(self):
        src = self.work / "ro.tar"
        folder = tarfile.TarInfo("locked")
        folder.type, folder.mode = tarfile.DIRTYPE, 0o555
        with tarfile.open(src, "w") as t:
            t.addfile(folder)
            t.add(PEEL, "locked/peel")
        proc = run(PEEL, "convert", "--to", "zip", src, config=self.config)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.listing(self.work), ["ro.tar", "ro.zip"])


# Leaves a partial page and a child of its own behind, then hangs.
SLOW = """#!/bin/sh
sleep 300 &
echo $$ $! > "$PIDS.tmp"
for prefix; do :; done
echo partial > "$prefix-1.png"
mv "$PIDS.tmp" "$PIDS"
wait
"""


class Stopping(FakePath):
    def setUp(self):
        super().setUp()
        self.real("python3", "sleep", "mv")
        if shutil.which("systemd-run"):
            self.real("systemd-run")
        self.fake("pdftoppm", SLOW)
        self.pids = self.tmp / "pids"
        self.src = self.work / "a.pdf"
        self.src.write_bytes(b"%PDF-1.4")

    def alive(self, pid):
        try:
            return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
        except OSError:
            return False

    def wait_for(self, check, what):
        end = time.monotonic() + 20
        while not check():
            self.assertLess(time.monotonic(), end, what)
            time.sleep(0.02)

    def start(self):
        self.pids.unlink(missing_ok=True)
        # A test run started with & ignores SIGINT, and children inherit that.
        old = signal.signal(signal.SIGINT, signal.default_int_handler)
        try:
            proc = subprocess.Popen([str(PEEL), "convert", "--to", "png", "--progress", str(self.src)],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                    env=dict(self.env(), PIDS=str(self.pids)))
        finally:
            signal.signal(signal.SIGINT, old)
        self.addCleanup(proc.stderr.close)
        self.addCleanup(proc.stdout.close)
        self.wait_for(self.pids.exists, "the fake converter did not start")
        return proc, [int(p) for p in self.pids.read_text().split()]

    def check_gone(self, pids):
        self.wait_for(lambda: not any(map(self.alive, pids)), "the converter is still running")
        self.wait_for(lambda: self.listing(self.work) == ["a.pdf"], "temp files were left behind")

    def test_signals(self):
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            with self.subTest(sig=sig.name):
                proc, pids = self.start()
                proc.send_signal(sig)
                self.assertEqual(proc.wait(timeout=20), 128 + sig)
                self.assertEqual(self.listing(self.work), ["a.pdf"])
                self.check_gone(pids)
                self.assertNotIn("Traceback", proc.stderr.read())
                self.assertNotIn('"done"', proc.stdout.read())

    def test_sigkill_as_the_shell_does_it(self):
        proc, pids = self.start()
        proc.kill()
        proc.wait(timeout=20)
        self.check_gone(pids)

    def test_reader_gone(self):
        self.fake("pdftoppm", "#!/bin/sh\nfor prefix; do :; done\nsleep 1\necho x > \"$prefix-1.png\"\n")
        proc = subprocess.Popen([str(PEEL), "convert", "--to", "png", "--progress", str(self.src), str(self.src)],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env())
        proc.stdout.readline()
        proc.stdout.close()
        self.assertEqual(proc.wait(timeout=20), 128 + signal.SIGPIPE)
        self.assertEqual(proc.stderr.read(), "")
        proc.stderr.close()
        self.assertEqual([n for n in self.listing(self.work) if n.startswith(".")], [])


class Notifications(FakePath):
    def setUp(self):
        super().setUp()
        self.real("python3")
        self.fake("notify-send", """#!/usr/bin/env python3
import json, os, sys
open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sent"), "a").write(json.dumps(sys.argv[1:]) + "\\n")
""")
        self.fake("env", f'#!/bin/sh\nexec {shutil.which("env")} "$@"\n')
        # One image per "p" in the file.
        self.fake("pdftoppm", """#!/usr/bin/env python3
import sys
data = open(sys.argv[-2]).read()
if "bad" in data:
    sys.exit("<b>broken</b> & gone")
for n in range(data.count("p")):
    open(f"{sys.argv[-1]}-{n + 1}.png", "w").write("x")
""")

    def pdf(self, name, content):
        path = self.work / name
        path.write_text(content)
        return path

    def sent(self, *files):
        log = self.bin / "sent"
        log.unlink(missing_ok=True)
        proc = self.peel("convert", "--to", "png", "--progress", "--notify", *files)
        self.finished = json.loads(proc.stdout.splitlines()[-1])
        self.assertNotIn("Traceback", proc.stderr)
        argv = json.loads(log.read_text())
        self.assertEqual(argv[:3], ["-a", "Peel", "--"])
        return argv[3:]

    def test_counts_files_and_outputs_apart(self):
        three, two = self.pdf("three.pdf", "ppp"), self.pdf("two.pdf", "pp")
        one, bad = self.pdf("one.pdf", "p"), self.pdf("bad.pdf", "bad")
        self.assertEqual(self.sent(one), ["Converted to PNG", "one.png"])
        self.assertEqual(self.sent(one, one), ["Converted to PNG", f"2 files in {self.work}"])
        self.assertEqual(self.sent(three), ["Converted to PNG", f"three.pdf: 3 files in {self.work}"])
        self.assertEqual(self.sent(three, two), ["Converted to PNG", f"5 files from 2 originals in {self.work}"])
        title, body = self.sent(three, bad)
        self.assertEqual(title, "Converted 1 of 2 to PNG")
        self.assertTrue(body.startswith("1 failed: "), body)
        self.assertEqual({k: self.finished[k] for k in ("ok", "converted", "failed")},
                         {"ok": 3, "converted": 1, "failed": 1})

    def test_outputs_in_several_folders(self):
        other = self.tmp / "other"
        other.mkdir()
        shutil.copy(self.pdf("a.pdf", "p"), other / "b.pdf")
        self.assertEqual(self.sent(self.work / "a.pdf", other / "b.pdf")[1], "2 files in 2 folders")

    def test_names_and_errors_are_not_markup(self):
        for name in ("<b>x<b>.pdf", "&lt;b&gt;x.pdf", "&#60;i>x.pdf", "<a href=evil>.pdf", r"\074b>\n.pdf"):
            with self.subTest(name=name):
                _, body = self.sent(self.pdf(name, "p"))
                self.check_inert(body, name[:-4] + ".png")
        self.check_inert(self.sent(self.pdf("bad.pdf", "bad"))[1], "<b>broken</b> & gone")

    def check_inert(self, body, meant):
        # notify-send runs g_strcompress on the body.
        body = body.encode("latin-1", "backslashreplace").decode("unicode_escape") if "\\" in body else body
        self.assertNotIn("<", body)
        # Omarchy's daemon decodes up to three times before it looks for tags.
        for _ in range(3):
            body = html.unescape(body)
            self.assertNotRegex(body, r"<[A-Za-z/]")
        self.assertEqual(body.replace("\u2060", ""), meant)

    def test_broken_notify_send_does_not_fail_the_job(self):
        (self.bin / "notify-send").write_text("#!/no/such/interpreter\n")
        proc = self.peel("convert", "--to", "png", "--notify", self.pdf("a.pdf", "p"))
        self.assertEqual((proc.returncode, proc.stderr), (0, ""))


class ChildOutput(unittest.TestCase):
    """run() of both programs, with small Python children."""

    def each(self):
        for script, name in ((PEEL, "peel_run"), (TOOL, "peel_tool_run")):
            with self.subTest(script=script.name):
                module = load(script, name)
                yield module, getattr(module, "PeelError", None) or module.ToolError

    def child(self, code):
        return [sys.executable, "-I", "-c", code]

    def test_much_stderr_does_not_block(self):
        code = "import sys; sys.stderr.write('x' * 99 + '\\n'); sys.stderr.write(('y' * 99 + '\\n') * 20000); print('end')"
        for module, _error in self.each():
            lines = []
            module.run(self.child(code), 30, on_line=lines.append)
            self.assertEqual(lines, ["end"])

    def test_error_is_the_last_stderr_line(self):
        code = "import sys; sys.stderr.write('y\\n' * 200000 + 'the reason\\n'); sys.exit(3)"
        for module, error in self.each():
            for on_line in (None, lambda line: None):
                with self.assertRaises(error) as caught:
                    module.run(self.child(code), 30, on_line=on_line)
                self.assertEqual(str(caught.exception), "the reason")

    def test_timeout_applies_while_output_is_read(self):
        for module, error in self.each():
            for on_line in (None, lambda line: None):
                start = time.monotonic()
                with self.assertRaises(error) as caught:
                    module.run(self.child("import time; time.sleep(60)"), 1, on_line=on_line)
                self.assertEqual(str(caught.exception), "timed out")
                self.assertLess(time.monotonic() - start, 20)


    def test_a_process_left_behind_does_not_block(self):
        for module, _error in self.each():
            start = time.monotonic()
            module.run(["sh", "-c", "setsid sleep 12 >/dev/null & exit 0"], 30)
            self.assertLess(time.monotonic() - start, 9)


class OddNames(Base):
    def test_long_and_non_utf8_names(self):
        self.png(self.work / "a.png")
        for name in ("\u6f22" * 80, "bad\udcff"):
            src = self.work / f"{name}.png"
            shutil.copy(self.work / "a.png", src)
            for argv in ((PEEL, "convert", "--to", "webp"), (TOOL, "run", "--tool", "rotate")):
                with self.subTest(name=ascii(name)[:12], script=argv[0].name):
                    proc = subprocess.run([*map(str, argv), "--", str(src)], capture_output=True, timeout=60,
                                          env=dict(os.environ, XDG_CONFIG_HOME=str(self.config)))
                    self.assertEqual((proc.returncode, proc.stderr), (0, b""))
                    self.assertTrue(Path(os.fsdecode(proc.stdout.rstrip(b"\n"))).is_file())


class ClosedReader(Base):
    def test_no_traceback(self):
        self.png(self.work / "a.png")
        for argv in ((PEEL, "convert", "--to", "webp", "--progress"), (TOOL, "run", "--tool", "rotate", "--progress"),
                     (PEEL, "convert", "--to", "webp"), (TOOL, "run", "--tool", "rotate"),
                     (PEEL, "targets"), (TOOL, "targets")):
            with self.subTest(argv=argv[1:], script=argv[0].name):
                proc = subprocess.Popen([*map(str, argv), "--", str(self.work / "a.png")],
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        env=dict(os.environ, XDG_CONFIG_HOME=str(self.config)))
                proc.stdout.close()
                err = proc.stderr.read()
                proc.stderr.close()
                self.assertEqual((proc.wait(60), err), (128 + signal.SIGPIPE, b""))


    def test_started_without_stdout(self):
        self.png(self.work / "a.png")
        for script in (PEEL, TOOL):
            with self.subTest(script=script.name):
                proc = subprocess.run(["sh", "-c", '"$0" targets -- "$1" >&-', str(script), str(self.work / "a.png")],
                                      stderr=subprocess.PIPE, timeout=60)
                self.assertEqual((proc.returncode, proc.stderr), (0, b""))


class LinkWithoutExtension(Base):
    def test_content_of_the_target_decides(self):
        self.png(self.work / "a.png")
        (self.work / "a.png").rename(self.work / "plain")
        (self.work / "link").symlink_to(self.work / "plain")
        for script in (PEEL, TOOL):
            with self.subTest(script=script.name):
                proc = run(script, "targets", "--json", "--", self.work / "link", config=self.config)
                data = json.loads(proc.stdout)
                self.assertTrue(data.get("convert") or data.get("tools"), proc.stdout + proc.stderr)


class MissingFolderNotice(FakePath):
    def test_the_notification_says_why_nothing_was_saved(self):
        self.png(self.work / "a.png")
        log = self.tmp / "sent"
        self.fake("notify-send", f'#!/bin/sh\nprintf "%s\\n" "$@" > {log}\n')
        self.configure(output={"location": "folder", "folder": str(self.tmp / "gone")})
        env = dict(self.env(), PATH=f"{self.bin}:{os.environ['PATH']}")
        for argv, title in (((PEEL, "convert", "--to", "webp"), "Could not convert to WebP"),
                            ((TOOL, "run", "--tool", "rotate"), "Rotate failed")):
            with self.subTest(script=argv[0].name):
                subprocess.run([*map(str, argv), "--notify", "--", str(self.work / "a.png")], env=env,
                               capture_output=True, timeout=60)
                sent = log.read_text()
                self.assertIn(title, sent)
                self.assertIn(f"output folder {self.tmp / 'gone'} is missing", sent)
                self.assertEqual(self.listing(self.work), ["a.png"])


class PagePublishing(Base):
    def test_failure_midway_takes_the_pages_back(self):
        peel = load(PEEL, "peel_pages")
        src = self.work / "a.pdf"
        src.write_bytes(b"x")

        def rasterise(_pdf, _out, _dpi, work):
            for n in range(3):
                (work / f"{n}.png").write_bytes(b"x" if n < 2 else b"")  # the third one is empty
            return [work / f"{n}.png" for n in range(3)]

        peel.rasterise = rasterise
        peel.engine_for = lambda *_: "poppler-raster"
        with self.assertRaises(peel.PeelError):
            peel.convert_one(src, "png", None, peel.effective_settings(peel.default_config()))
        self.assertEqual(self.listing(self.work), ["a.pdf"])


class SvgMetadata(Base):
    @unittest.skipUnless(shutil.which("rsvg-convert"), "rsvg-convert needed")
    def test_png_never_carries_any(self):
        src = self.work / "a.svg"
        src.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="4" height="3"><title>SECRET</title>'
                       '<metadata>SECRET</metadata><rect width="4" height="3"/></svg>')
        for keep in (True, False):
            (self.config / "peel").mkdir(exist_ok=True)
            (self.config / "peel" / "config.json").write_text(json.dumps({"advanced": {"metadata.keep": keep}}))
            proc = run(PEEL, "convert", "--to", "png", src, config=self.config)
            data, at, chunks = Path(proc.stdout.strip()).read_bytes(), 8, set()
            while at < len(data):
                size = int.from_bytes(data[at:at + 4], "big")
                chunks.add(data[at + 4:at + 8])
                at += size + 12
            self.assertFalse(chunks & {b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME"}, chunks)


if __name__ == "__main__":
    unittest.main()
