"""Static checks on the QML and its text catalog. Nothing is loaded or drawn."""

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QML = {p.name: p.read_text() for p in sorted(ROOT.glob("*.qml"))}
CODE = {**QML, **{p.name: p.read_text() for p in sorted(ROOT.glob("*.js"))}}
CLDR = {"zero", "one", "two", "few", "many", "other"}


def blank(source, strings=False):
    """source with comments (and the insides of strings) as spaces, so offsets and lines stay."""
    def hide(match):
        text = match[0]
        if text[0] in "\"'`":
            return text[0] + re.sub(r"[^\n]", " ", text[1:-1]) + text[0] if strings else text
        return re.sub(r"[^\n]", " ", text)
    return re.sub(r""""(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`|//[^\n]*|/\*.*?\*/""",
                  hide, source, flags=re.DOTALL)


def line_of(source, offset):
    return source.count("\n", 0, offset) + 1


def own_lines(source, opening):
    """What stands directly in the block whose { is at opening, without its nested blocks."""
    depth, out = 0, []
    for char in source[opening:]:
        depth += char == "{"
        if depth == 1:
            out.append(char)
        depth -= char == "}"
        if depth == 0:
            break
    return "".join(out)


class Appearance(unittest.TestCase):
    def absent(self, pattern, why):
        for name, source in QML.items():
            for match in re.finditer(pattern, blank(source)):
                self.fail(f"{name}:{line_of(source, match.start())}: {match[0]!r}: {why}")

    def test_every_text_sets_its_format(self):
        # The default, AutoText, would read a file name such as <b>.png as markup.
        missing, seen = [], 0
        for name, source in QML.items():
            code = blank(source, strings=True)
            for match in re.finditer(r"(?<![\w.])Text\s*\{", code):
                seen += 1
                if not re.search(r"\btextFormat\s*:", own_lines(code, match.end() - 1)):
                    missing.append(f"{name}:{line_of(source, match.start())}")
        self.assertGreater(seen, 20)
        self.assertEqual(missing, [])

    def test_theme_colours(self):
        self.absent(r"Qt\.darker", "darker is wrong on light themes")
        self.absent(r"(?i)#e8a64a", "the theme has a warning colour")

    def test_motion_follows_the_shell(self):
        self.absent(r"Easing\.OutQuad\b", "not one of the shell's curves")
        self.absent(r"\bduration\s*:(?!\s*Style\.duration\()[^\n;}]*", "use Style.duration(), which follows the user's setting")


class Catalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = ROOT / "i18n" / "en.json"
        if not path.is_file():
            raise AssertionError("i18n/en.json is missing")
        pairs = json.loads(path.read_text(), object_pairs_hook=lambda p: p)
        cls.names = [k for k, _ in pairs]
        cls.catalog = json.loads(path.read_text())

    def calls(self):
        """(where, t or tn, key, whether the key goes on in code) for every literal key."""
        for name, source in CODE.items():
            for m in re.finditer(r"""\bstrings\.(tn?)\(\s*(["'])((?:\\.|(?!\2).)*)\2\s*(\+)?""", blank(source)):
                yield f"{name}:{line_of(source, m.start())}", m[1], m[3], bool(m[4])

    def test_entries(self):
        self.assertEqual(len(self.names), len(set(self.names)), "a key is there twice")
        for key, value in self.catalog.items():
            with self.subTest(key):
                if isinstance(value, dict):
                    self.assertLessEqual({"one", "other"}, set(value))
                    self.assertLessEqual(set(value), CLDR)
                    self.assertTrue(all(isinstance(v, str) and v for v in value.values()))
                else:
                    self.assertIsInstance(value, str)
                    self.assertTrue(value)

    def test_every_key_used_exists(self):
        calls = list(self.calls())
        self.assertGreater(len(calls), 20)
        problems = []
        for where, function, key, partial in calls:
            found = [v for k, v in self.catalog.items() if (k.startswith(key) if partial else k == key)]
            if not found:
                problems.append(f"{where}: {key} is not in en.json")
            elif not partial and isinstance(found[0], dict) != (function == "tn"):
                problems.append(f"{where}: {key} is {'' if function == 't' else 'not '}a plural entry")
        self.assertEqual(problems, [])

    def test_backend_labels_have_keys(self):
        """The keys Shared.js builds from the tool options. Labels that are only a number
        and a unit (25%, 180°, -60 dB) may fall back to the backend's text."""
        wanted = {}
        for field in json.loads((ROOT / "registry" / "tool-options.json").read_text())["fields"]:
            key = "field." + field["key"]
            wanted[key] = field["label"]
            for extra in ("description", "placeholder"):
                if field.get(extra):
                    wanted[f"{key}.{extra}"] = field[extra]
            for choice in field.get("choices", []):
                wanted[f"{key}.choice.{choice['value']}"] = choice["label"]
        wanted = {k: v for k, v in wanted.items() if k in self.catalog or re.search(r"[A-Za-z]{3}", v)}
        self.assertEqual({k: self.catalog.get(k) for k in wanted}, wanted)


class Manifest(unittest.TestCase):
    def test_entry_points_exist(self):
        manifest = json.loads((ROOT / "manifest.json").read_text())
        self.assertLessEqual({"service", "barWidget"}, set(manifest["entryPoints"]))
        for path in manifest["entryPoints"].values():
            self.assertTrue((ROOT / path).is_file(), path)

    @unittest.skipUnless(shutil.which("omarchy") and shutil.which("jq"), "omarchy and jq required")
    def test_omarchy_accepts_it(self):
        proc = subprocess.run(["omarchy", "plugin", "validate", str(ROOT)], capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
