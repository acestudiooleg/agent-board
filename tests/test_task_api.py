import http.client
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from agent_board.board import Board
from agent_board.config import Config
from agent_board.server import board_payload, make_handler
from agent_board.store import Store
from tests.helpers import assistant, human, write_lines


class TaskApiTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = self.root / "server/shop"
        (self.project / ".git").mkdir(parents=True)
        write_lines(self.root / "claude/projects/-p/aaa.jsonl", [human("привіт", cwd=str(self.project)), assistant("вітаю")])
        cfg = Config(claude_dir=self.root / "claude", db_path=self.root / "b.db", home=self.root, summary_enabled=False)
        self.board = Board(cfg, Store(cfg.db_path))
        self.addCleanup(self.board.close)
        self.board.scan()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.board, cfg, launcher=lambda *a, **k: None))
        httpd.daemon_threads = True
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.port = httpd.server_address[1]

    def post(self, path, body, origin=True):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = {"Content-Type": "application/json", **({"Origin": f"http://127.0.0.1:{self.port}"} if origin else {})}
        conn.request("POST", path, body=json.dumps(body), headers=h)
        r = conn.getresponse()
        data = json.loads(r.read())
        conn.close()
        return r.status, data

    def test_add_edit_confirm_delete(self):
        version = self.board.snapshot()[0]
        status, t = self.post("/api/tasks", {"action": "add", "project": "shop", "title": "Фільтр"})
        self.assertEqual((status, t["project"], t["state"]), (200, "shop", "todo"))
        self.assertGreater(self.board.snapshot()[0], version, "сторінки отримують подію")
        self.assertEqual(board_payload(self.board)["tasks"][0]["title"], "Фільтр")
        self.assertEqual(self.post("/api/tasks", {"action": "edit", "id": t["id"], "title": "Фільтр ціни", "body": "від і до"})[1]["body"], "від і до")
        self.board.tasks.update(t["id"], state="draft")
        self.assertEqual(self.post("/api/tasks", {"action": "confirm", "id": t["id"]})[1]["state"], "todo")
        self.assertEqual(self.post("/api/tasks", {"action": "delete", "id": t["id"]}), (200, {"ok": True}))
        self.assertEqual(board_payload(self.board)["tasks"], [])

    def test_rejects(self):
        for body in ({"action": "add", "project": "nope", "title": "x"}, {"action": "add", "root": "/etc", "title": "x"}, {"action": "add", "project": "shop", "title": ""},
                     {"action": "edit", "id": True, "title": "x"},
                     {"action": "edit", "id": 99, "title": "x"}, {"action": "nope"}, {"action": "edit", "id": "1", "title": "x"}):
            self.assertEqual(self.post("/api/tasks", body)[0], 400, body)
        self.assertEqual(self.post("/api/tasks", {"action": "add", "project": "shop", "title": "x"}, origin=False)[0], 403)

    def test_tasks_script_is_served(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", "/tasks.js")
        r = conn.getresponse()
        self.assertEqual((r.status, r.getheader("Content-Type").split(";")[0]), (200, "text/javascript"))
        self.assertIn(b"window.Tasks", r.read())

    def test_edit_only_draft_or_todo(self):
        t = self.post("/api/tasks", {"action": "add", "project": "shop", "title": "a"})[1]
        self.board.tasks.update(t["id"], state="running")
        self.assertEqual(self.post("/api/tasks", {"action": "edit", "id": t["id"], "title": "b"})[0], 400)
        self.assertEqual(self.board.tasks.get(t["id"])["title"], "a")

    def test_worktree_card_is_not_the_root(self):
        wt = self.root / "server/shop-wt"
        wt.mkdir(parents=True)
        (wt / ".git").write_text(f"gitdir: {self.project}/.git/worktrees/x\n")
        write_lines(self.root / "claude/projects/-w/bbb.jsonl", [human("ще", cwd=str(wt)), assistant("ок")])
        self.board.scan()
        self.assertEqual(self.board.project_root("shop"), {"path": str(self.project), "project": "shop"})
        self.assertIsNone(self.board.project_root("nope"))

    def test_user_project_path_wins(self):
        other = self.root / "elsewhere"
        other.mkdir()
        self.board.save_project(str(other), "shop")
        self.assertEqual(self.board.project_root("shop")["path"], str(other))

    def test_run_through_api(self):
        from agent_board.runner import Runner
        from tests.test_runner import FakeTerminals
        t = self.post("/api/tasks", {"action": "add", "project": "shop", "title": "a"})[1]
        self.assertEqual(self.post("/api/tasks/run", {"ids": [t["id"]]})[0], 404, "без термінала дошки запуску немає")
        self.board.runner = Runner(self.board.tasks, FakeTerminals(), self.root / "wt")
        version = self.board.snapshot()[0]
        self.assertEqual(self.post("/api/tasks/run", {"ids": [t["id"]]}), (200, {"started": [t["id"]], "errors": {}}))
        self.assertEqual(self.board.tasks.get(t["id"])["state"], "running")
        self.assertGreater(self.board.snapshot()[0], version)
        self.assertEqual(self.post("/api/tasks/run", {"ids": "1"})[0], 400)
        self.assertEqual(self.post("/api/tasks/run", {"ids": [t["id"]]}, origin=False)[0], 403)
