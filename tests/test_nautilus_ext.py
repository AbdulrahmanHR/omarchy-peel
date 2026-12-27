import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
EXT = os.path.join(HERE, "..", "nautilus", "peel.py")
PEEL = os.path.normpath(os.path.join(HERE, "..", "bin", "peel"))


class FakeMenuItem:
    def __init__(self, name="", label="", tip="", icon=""):
        self.name, self.label, self.submenu, self.handlers = name, label, None, []

    def set_submenu(self, menu):
        self.submenu = menu

    def connect(self, _sig, fn, *args):
        self.handlers.append((fn, args))

    def activate(self):
        for fn, args in self.handlers:
            fn(self, *args)


class FakeMenu:
    def __init__(self):
        self.items = []

    def append_item(self, item):
        self.items.append(item)


class FakeFile:
    def __init__(self, path, scheme="file", directory=False, mime="application/octet-stream"):
        self.path, self.scheme, self.directory, self.mime = path, scheme, directory, mime

    def get_mime_type(self):
        return self.mime

    def get_uri_scheme(self):
        return self.scheme

    def is_directory(self):
        return self.directory

    def get_location(self):
        return types.SimpleNamespace(get_path=lambda: self.path)


def load_extension():
    gi = types.ModuleType("gi")
    gi.require_version = lambda *a, **k: None
    repo = types.ModuleType("gi.repository")
    nautilus = types.SimpleNamespace(
        MenuProvider=type('MenuProvider', (), {}), MenuItem=FakeMenuItem, Menu=FakeMenu
    )
    repo.GObject = types.SimpleNamespace(GObject=type('GObject', (), {}))
    repo.Nautilus = nautilus
    gi.repository = repo
    sys.modules.update({"gi": gi, "gi.repository": repo})
    spec = importlib.util.spec_from_file_location("peel_nautilus_ext", EXT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@unittest.skipUnless(shutil.which("magick"), "ImageMagick required")
class NautilusExtTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.png = os.path.join(cls.tmp, "a.png")
        subprocess.run(["magick", "-size", "8x8", "xc:red", "PNG:" + cls.png], check=True)
        # Unknown extension and content that sniffs as application/octet-stream
        cls.txt = os.path.join(cls.tmp, "n.xyz")
        with open(cls.txt, "wb") as f:
            f.write(bytes(range(256)) * 4)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.mod = load_extension()
        self.mod.find_peel = lambda: PEEL
        self.ext = self.mod.PeelAction()

    def test_png_submenu(self):
        items = self.ext.get_file_items([FakeFile(self.png)])
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].label, "Convert to")
        labels = [i.label for i in items[0].submenu.items]
        self.assertIn("WebP", labels)
        self.assertNotIn("PNG", labels)

    def test_legacy_signature(self):
        items = self.ext.get_file_items(None, [FakeFile(self.png)])
        self.assertEqual(len(items), 1)

    def test_no_items_for_dir_txt_remote(self):
        self.assertEqual(self.ext.get_file_items([FakeFile(self.tmp, directory=True)]), [])
        self.assertEqual(self.ext.get_file_items([FakeFile(self.txt)]), [])
        self.assertEqual(self.ext.get_file_items([FakeFile(self.png, scheme="smb")]), [])

    def activated(self, items, label="WebP"):
        """The files a menu entry passes to peel, or None when it starts nothing."""
        entry = next(i for i in items[0].submenu.items if i.label == label)
        calls = []
        with mock.patch.object(self.mod.subprocess, "Popen", lambda argv, **kw: calls.append(argv)):
            entry.activate()
        return calls[0][calls[0].index("--") + 1:] if calls else None

    def test_mixed_selection_converts_only_what_it_can(self):
        gone = os.path.join(self.tmp, "gone.png")
        items = self.ext.get_file_items([
            FakeFile(self.tmp, directory=True), FakeFile(self.txt), FakeFile(self.png),
            FakeFile("/elsewhere/b.png", scheme="sftp"), FakeFile(gone)])
        self.assertEqual(items[0].label, "Convert 1 of 5 to")
        self.assertEqual(self.activated(items), [self.png])

    def test_folder_named_like_a_file_is_left_out(self):
        folder = os.path.join(self.tmp, "folder.png")
        os.mkdir(folder)
        self.addCleanup(os.rmdir, folder)
        # is_directory() can lag behind; the disk decides
        self.assertEqual(self.ext.get_file_items([FakeFile(folder)]), [])
        self.assertEqual(self.activated(self.ext.get_file_items([FakeFile(folder), FakeFile(self.png)])),
                         [self.png])

    def test_no_local_path(self):
        self.assertEqual(self.ext.get_file_items([FakeFile(None)]), [])

    def test_no_common_format_no_items(self):
        archive = os.path.join(self.tmp, "a.tar")
        with open(archive, "wb") as f:
            f.write(bytes(10240))
        self.assertEqual(self.ext.get_file_items([FakeFile(self.png), FakeFile(archive)]), [])

    def test_file_gone_before_the_click(self):
        copy = os.path.join(self.tmp, "copy.png")
        shutil.copy(self.png, copy)
        both = self.ext.get_file_items([FakeFile(copy), FakeFile(self.png)])
        alone = self.ext.get_file_items([FakeFile(copy)])
        os.unlink(copy)
        self.assertEqual(self.activated(both), [self.png])
        self.assertIsNone(self.activated(alone))

    def test_mixed_cache_spares_peel(self):
        calls = []
        real = self.mod.subprocess.run
        with mock.patch.object(self.mod.subprocess, "run", lambda *a, **k: (calls.append(a), real(*a, **k))[1]):
            for _ in range(2):
                self.ext.get_file_items([FakeFile(self.png), FakeFile(self.txt)])
        self.assertEqual(len(calls), 2)  # everything, then without the unsupported file

    def test_no_peel_no_items(self):
        self.mod.find_peel = lambda: None
        self.assertEqual(self.ext.get_file_items([FakeFile(self.png)]), [])

    def test_activate_popen(self):
        items = self.ext.get_file_items([FakeFile(self.png)])
        entry = next(i for i in items[0].submenu.items if i.label == "WebP")
        calls = []
        real = subprocess.Popen
        subprocess.Popen = lambda argv, **kw: calls.append((argv, kw))
        try:
            entry.activate()
        finally:
            subprocess.Popen = real
        argv, kw = calls[0]
        self.assertEqual(argv, [PEEL, "convert", "--to", "webp", "--notify", "--", self.png])
        self.assertTrue(kw["start_new_session"])
        self.assertEqual(kw["stdin"], subprocess.DEVNULL)
        self.assertEqual(kw["stdout"], subprocess.DEVNULL)
        self.assertEqual(kw["stderr"], subprocess.DEVNULL)

    def test_cache(self):
        calls = []
        real = self.mod.subprocess.run
        self.mod.subprocess.run = lambda *a, **k: (calls.append(a), real(*a, **k))[1]
        try:
            self.ext.get_file_items([FakeFile(self.png)])
            self.ext.get_file_items([FakeFile(self.png)])
        finally:
            self.mod.subprocess.run = real
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
