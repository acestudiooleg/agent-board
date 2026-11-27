import http.client
import io
import os
import json
import tempfile
import threading
import unittest
from unittest import mock
from http.server import ThreadingHTTPServer
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from agent_board.board import Board
from agent_board.config import Config
from agent_board.server import board_payload, make_handler
from agent_board.store import Store
from tests.helpers import assistant, human, write_lines


class TaskApiTest(unittest.TestCase):
    def setUp(self):
        self.launched = []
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
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.board, cfg, launcher=lambda argv, **k: self.launched.append(argv)))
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

    def test_move_to_other_project(self):
        other = self.root / "server/blog"
        other.mkdir(parents=True)
        self.board.save_project(str(other), "blog")
        self.assertEqual(board_payload(self.board)["task_projects"], ["blog", "shop"])
        t = self.post("/api/tasks", {"action": "add", "project": "shop", "title": "a"})[1]
        status, moved = self.post("/api/tasks", {"action": "move", "id": t["id"], "project": "blog"})
        self.assertEqual((status, moved["project"], moved["root"], moved["state"]), (200, "blog", str(other), "todo"))
        self.assertEqual(self.post("/api/tasks", {"action": "move", "id": t["id"], "project": "nope"})[0], 400)
        self.board.tasks.update(t["id"], state="draft")
        self.assertEqual(self.post("/api/tasks", {"action": "move", "id": t["id"], "project": "shop"})[1]["state"], "draft")
        self.board.tasks.update(t["id"], state="running")
        self.assertEqual(self.post("/api/tasks", {"action": "move", "id": t["id"], "project": "blog"})[0], 400)
        self.assertEqual(self.board.tasks.get(t["id"])["project"], "shop")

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

    def test_project_at(self):
        self.assertEqual(self.board.project_at(str(self.project)), "shop", "корінь картки")
        self.assertIsNone(self.board.project_at(str(self.project / "src")))
        self.assertIsNone(self.board.project_at(None))
        mine = self.root / "work/site"
        mine.mkdir(parents=True)
        self.board.save_project(str(mine), "site")
        self.assertEqual(self.board.project_at(str(mine)), "site", "ваш проєкт із «Проєктів»")

    def test_cli_reports_to_board(self):
        from agent_board import task_cli
        from agent_board.runner import Runner
        t = self.board.tasks.add(str(self.project), "shop", "Задача")
        self.board.tasks.update(t["id"], state="running", session_id="s-1")
        self.board.runner = Runner(self.board.tasks, None, self.root / "wt", project_for=self.board.project_at)
        with mock.patch.dict(os.environ, {"AGENT_BOARD_PORT": str(self.port), "AGENT_BOARD_SESSION": "s-2"}), redirect_stderr(io.StringIO()) as err:
            self.assertEqual(task_cli.main(["note", str(t["id"]), "half"]), 1)
        self.assertIn("не ваша задача", err.getvalue())
        with mock.patch.dict(os.environ, {"AGENT_BOARD_PORT": str(self.port), "AGENT_BOARD_SESSION": "s-1"}), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(task_cli.main(["note", str(t["id"]), "half"]), 0)
            self.assertEqual(task_cli.main(["review", str(t["id"])]), 2, "без тексту звіту")
            self.assertEqual(task_cli.main(["note", str(t["id"]), " "]), 2)
            self.assertEqual(task_cli.main(["review", str(t["id"]), "зроблено,", "тести OK"]), 0)
            self.assertEqual(task_cli.main(["review", "abc", "x"]), 2)
            self.assertEqual(task_cli.main(["review", str(t["id"]), "ще"]), 1, "уже не в роботі")
            with mock.patch("os.getcwd", return_value=str(self.project)):
                self.assertEqual(task_cli.main(["add", "--draft", "Нова", "опис"]), 0)
            with mock.patch("os.getcwd", return_value=str(self.root / "wt/shop/1-x")):
                self.assertEqual(task_cli.main(["add", "--draft", "Нова"]), 1, "worktree — не проєкт дошки")
            with mock.patch.dict(os.environ, {"AGENT_BOARD_CWD": str(self.project)}), mock.patch("os.getcwd", return_value="/"):
                self.assertEqual(task_cli.main(["add", "--draft", "Ще"]), 0, "тека, з якої запустили ./agent-board (він робить cd)")
        self.assertEqual(self.board.tasks.get(t["id"])["report"], "зроблено, тести OK")
        self.assertEqual([(x["title"], x["state"], x["body"]) for x in self.board.tasks.list()][1:], [("Нова", "draft", "опис"), ("Ще", "draft", "")])
        with mock.patch.dict(os.environ, {}, clear=True), redirect_stderr(io.StringIO()):
            self.assertEqual(task_cli.main(["review", str(t["id"]), "x"]), 1)  # не з терміналу дошки

    def test_compose_through_api_and_cli_add(self):
        from agent_board import task_cli
        from agent_board.runner import Runner
        from agent_board.server import board_payload
        from tests.test_runner import FakeTerminals
        terms = FakeTerminals()
        self.board.runner = Runner(self.board.tasks, terms, self.root / "wt")
        self.assertEqual(self.post("/api/tasks/compose", {"project": "nope"})[0], 400)
        status, d = self.post("/api/tasks/compose", {"project": "shop"})
        self.assertEqual((status, d["project"], d["root"]), (200, "shop", str(self.project)))
        self.assertEqual(board_payload(self.board)["composers"], {d["id"]: {"root": str(self.project), "project": "shop"}})
        with mock.patch.dict(os.environ, {"AGENT_BOARD_PORT": str(self.port), "AGENT_BOARD_SESSION": d["id"]}), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(task_cli.main(["add", "Фільтр за ціною", "Що зробити:", "фільтр"]), 0)
            self.assertEqual(task_cli.main(["add"]), 2)
        with mock.patch.dict(os.environ, {"AGENT_BOARD_PORT": str(self.port), "AGENT_BOARD_SESSION": "інша"}), redirect_stderr(io.StringIO()) as err:
            self.assertEqual(task_cli.main(["add", "x"]), 1)
        self.assertIn("Нова задача", err.getvalue())
        self.assertEqual([(t["title"], t["state"], t["body"]) for t in self.board.tasks.list()], [("Фільтр за ціною", "todo", "Що зробити: фільтр")])
        terms.free = 0
        self.assertTrue(self.post("/api/tasks/compose", {"project": "shop"})[1].get("full"))

    def test_cli_board_down(self):
        from agent_board import task_cli
        with mock.patch.dict(os.environ, {"AGENT_BOARD_PORT": "1"}), redirect_stderr(io.StringIO()) as err:
            self.assertEqual(task_cli.main(["review", "1", "x"]), 1)
        self.assertIn("дошка не відповідає", err.getvalue())

    def test_agent_board_task_subcommand(self):
        from agent_board import cli
        with mock.patch("agent_board.task_cli.main", return_value=0) as m:
            self.assertEqual(cli.main(["task", "review", "1", "x"]), 0)
        m.assert_called_once_with(["review", "1", "x"])

    def test_editor_opens_worktree_of_active_task(self):
        wt = self.root / "wt"
        wt.mkdir()
        t = self.board.tasks.add(str(self.project), "shop", "a")
        self.board.tasks.update(t["id"], state="review", worktree=str(wt))
        with mock.patch("agent_board.editor.command", return_value="code"):
            self.assertEqual(self.post("/api/editor", {"path": str(wt)})[0], 200)
            self.assertEqual(self.launched[-1], ["code", str(wt)])
            self.board.tasks.update(t["id"], state="done")
            self.assertEqual(self.post("/api/editor", {"path": str(wt)})[0], 404)
