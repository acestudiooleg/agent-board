import json
import shutil
import subprocess
import unittest
from pathlib import Path

JS = (Path(__file__).resolve().parent.parent / "web" / "cats.js").read_text(encoding="utf-8")


@unittest.skipUnless(shutil.which("node"), "потрібен node")
class CatsTest(unittest.TestCase):
    def run_js(self, code):
        src = "const window = {};\n" + JS + "\nconst C = window.Cats;\nconsole.log(JSON.stringify((() => {" + code + "})()));"
        r = subprocess.run(["node", "-e", src], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_look_is_stable_for_one_id(self):
        a, b = self.run_js('return [C.catLook("5f2c-aa"), C.catLook("5f2c-aa")];')
        self.assertEqual(a, b)
        self.assertEqual(set(a), {"coat", "pattern", "accessory", "name"})

    def test_looks_differ_between_ids(self):
        looks = self.run_js('return Array.from({length: 60}, (_, i) => C.catLook("session-" + i));')
        self.assertGreaterEqual(len({l["name"] for l in looks}), 15)
        self.assertGreaterEqual(len({l["coat"] for l in looks}), 5)
        self.assertGreaterEqual(len({l["pattern"] for l in looks}), 3)
        self.assertGreaterEqual(len({l["accessory"] for l in looks}), 4)

    def test_enough_names(self):
        names = self.run_js("return C.NAMES;")
        self.assertGreaterEqual(len(names), 30)
        self.assertEqual(len(names), len(set(names)))
