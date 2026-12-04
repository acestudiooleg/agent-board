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

    def mood(self, card, age):
        card = {"id": "x", "last_activity": 1000, **card}
        return self.run_js(f"return C.catMood({json.dumps(card)}, {1000 + age});")

    def test_mood_table(self):
        cases = [
            ({"state": "waiting", "live_status": "waiting"}, 9999, "alert"),
            ({"state": "done", "live_status": "waiting"}, 9999, "alert"),
            ({"state": "working", "live_status": "busy"}, 9999, "typing"),
            ({"state": "waiting", "live_status": "idle"}, 10, "party"),
            ({"state": "waiting", "live_status": "idle"}, 9999, "watch"),
            ({"state": "waiting_bg", "live_status": "shell"}, 10, "yarn"),
            ({"state": "idle_live", "live_status": "idle"}, 10, "groom"),
            ({"state": "sleeping", "live_status": None}, 10, "doze"),
            ({"state": "done", "live_status": None}, 10, "doze"),
            ({"state": "snoozed", "live_status": None}, 10, "doze"),
            ({"state": "sleeping", "live_status": None}, 9999, "hidden"),
        ]
        for card, age, want in cases:
            with self.subTest(card=card, age=age):
                self.assertEqual(self.mood(card, age), want)

    def test_mood_time_boundaries(self):
        self.assertEqual(self.mood({"state": "waiting"}, 179), "party")
        self.assertEqual(self.mood({"state": "waiting"}, 180), "watch")
        self.assertEqual(self.mood({"state": "sleeping"}, 299), "doze")
        self.assertEqual(self.mood({"state": "sleeping"}, 300), "hidden")

    def test_order_by_mood_then_recent(self):
        cards = [
            {"id": "old-sleep", "state": "sleeping", "last_activity": 0},
            {"id": "work-old", "state": "working", "last_activity": 900},
            {"id": "ask", "state": "waiting", "live_status": "waiting", "last_activity": 100},
            {"id": "work-new", "state": "working", "last_activity": 990},
            {"id": "nap", "state": "done", "last_activity": 950},
            {"id": "old-sleep-2", "state": "sleeping", "last_activity": 5},
        ]
        r = self.run_js(f"const o = C.orderCats({json.dumps(cards)}, 1000); return [o.shown.map(x => x.card.id + ':' + x.mood), o.sleeping];")
        self.assertEqual(r, [["ask:alert", "work-new:typing", "work-old:typing", "nap:doze"], 2])

    def test_every_look_and_mood_draws(self):
        bad = self.run_js("""
          const out = [];
          for (const coat of Object.keys(C.COATS)) for (const pattern of ["none", "stripes", "spots", "socks"])
            for (const accessory of ["none", "scarf", "glasses", "headphones", "bow", "hat"])
              for (const mood of ["alert", "typing", "party", "watch", "yarn", "groom", "doze"]) {
                const h = C.catHtml({coat, pattern, accessory, name: "Мурчик"}, mood, "назва");
                if (!h.includes("<svg") || /undefined|NaN/.test(h)) out.push([coat, pattern, accessory, mood]);
              }
          return out;""")
        self.assertEqual(bad, [])

    def test_html_escapes_labels(self):
        h = self.run_js('return C.catHtml({coat: "рудий", pattern: "none", accessory: "none", name: "Мурчик"}, "watch", "<b>&");')
        self.assertIn("&lt;b&gt;&amp;", h)
        self.assertNotIn("<b>", h)

    def test_doze_has_no_accessory_and_mood_marks(self):
        r = self.run_js("""const L = {coat: "сірий", pattern: "none", accessory: "hat", name: "Тінь"};
          return ["doze", "alert", "party"].map(m => C.catHtml(L, m, "x"));""")
        self.assertNotIn('class="acc', r[0])
        self.assertIn("❗", r[1])
        self.assertIn("💛", r[2])

    def test_names_unique_within_strip(self):
        r = self.run_js("""
          const cards = Array.from({length: 30}, (_, i) => ({id: "s" + i, state: "working", last_activity: 990 - i}));
          const a = C.orderCats(cards, 1000).shown.map(x => x.name);
          const b = C.orderCats(cards, 1000).shown.map(x => x.name);
          return [a.length, new Set(a).size, a.join() === b.join(), a[0] === C.catLook("s0").name || a.includes(C.catLook("s0").name)];""")
        self.assertEqual(r, [30, 30, True, True])
