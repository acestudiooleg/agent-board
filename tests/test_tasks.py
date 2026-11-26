import tempfile
import unittest
from pathlib import Path

from agent_board.tasks import Tasks, TaskError


class TasksTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "b.db"
        self.t = Tasks(self.path)
        self.addCleanup(self.t.close)

    def test_add_and_list(self):
        a = self.t.add("/p/shop", "shop", "Фільтр за ціною", "опис")
        self.assertEqual((a["id"], a["state"], a["title"], a["body"]), (1, "todo", "Фільтр за ціною", "опис"))
        self.t.add("/p/shop", "shop", "Чернетка", state="draft")
        self.assertEqual([x["title"] for x in self.t.list()], ["Фільтр за ціною", "Чернетка"])

    def test_survives_reopen(self):
        self.t.add("/p/shop", "shop", "Задача")
        self.t.close()
        again = Tasks(self.path)
        self.addCleanup(again.close)
        self.assertEqual(again.list()[0]["title"], "Задача")

    def test_body_limit(self):
        self.t.add("/p/shop", "shop", "Задача", "я" * 6000)
        with self.assertRaises(TaskError):
            self.t.add("/p/shop", "shop", "Задача", "я" * 6001)

    def test_update_only_known_fields(self):
        a = self.t.add("/p/shop", "shop", "Задача")
        b = self.t.update(a["id"], state="running", session_id="s1", branch="task/1-x")
        self.assertEqual((b["state"], b["session_id"], b["branch"]), ("running", "s1", "task/1-x"))
        self.assertGreaterEqual(b["updated"], a["updated"])
        with self.assertRaises(TaskError):
            self.t.update(a["id"], id=5)
        with self.assertRaises(TaskError):
            self.t.update(a["id"], state="weird")
        with self.assertRaises(TaskError):
            self.t.update(999, state="done")

    def test_validation(self):
        for title in ("", "   ", "x" * 301):
            with self.assertRaises(TaskError):
                self.t.add("/p", "p", title)
        with self.assertRaises(TaskError):
            self.t.add("/p", "p", "ok", "x" * 20001)

    def test_delete_only_when_nothing_runs(self):
        a = self.t.add("/p", "p", "a")
        self.t.update(a["id"], state="running")
        with self.assertRaises(TaskError):
            self.t.delete(a["id"])
        self.t.update(a["id"], state="cancelled")
        self.t.delete(a["id"])
        self.assertEqual(self.t.list(), [])

    def test_old_finished_are_hidden(self):
        a = self.t.add("/p", "p", "a")
        self.t.update(a["id"], state="done")
        self.assertEqual(len(self.t.list(max_age_days=14)), 1)
        self.assertEqual(self.t.list(max_age_days=14, now=a["updated"] + 15 * 86400), [])

    def test_composers_survive_reopen(self):
        self.t.add_composer("s1", "/p/shop", "shop")
        self.t.close()
        again = Tasks(self.path)
        self.addCleanup(again.close)
        self.assertEqual(again.composers(), {"s1": {"root": "/p/shop", "project": "shop"}})
