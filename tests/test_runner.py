import shutil
import tempfile
import unittest
from pathlib import Path

from agent_board.runner import Runner, agent_prompt, slug
from agent_board.tasks import Tasks
from tests.test_worktrees import git


class FakeTerminals:
    def __init__(self, free=12):
        self.started, self.free = [], free

    def start(self, sid, cwd, cols=120, rows=36, new=False, prompt="", env=None):
        from agent_board.terminal import TerminalsFull
        if len(self.started) >= self.free:
            raise TerminalsFull("уже відкрито")
        self.started.append({"sid": sid, "cwd": cwd, "new": new, "prompt": prompt, "env": env or {}})
        return "ab-" + sid


@unittest.skipUnless(shutil.which("git"), "потрібен git")
class RunnerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.repo = self.tmp / "shop"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "T")
        (self.repo / "a.txt").write_text("1\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "init")
        self.tasks = Tasks(self.tmp / "b.db")
        self.addCleanup(self.tasks.close)
        self.terms = FakeTerminals()
        self.runner = Runner(self.tasks, self.terms, self.tmp / "worktrees")

    def branches(self):
        return git(self.repo, "branch", "--list", "task/*", "--format=%(refname:short)").split()

    def test_slug(self):
        self.assertEqual(slug("Фільтр за ціною!"), "filtr-za-tsinoiu")
        self.assertEqual(slug("!!!"), "task")
        self.assertLessEqual(len(slug("дуже " * 40)), 40)

    def test_run_agent_creates_worktree_and_prompt(self):
        t = self.tasks.add(str(self.repo), "shop", "Фільтр за ціною", "від і до")
        result = self.runner.run([t["id"]])
        self.assertEqual(result, {"started": [t["id"]], "errors": {}})
        t = self.tasks.get(t["id"])
        self.assertEqual((t["state"], t["mode"], t["base_branch"]), ("running", "agent", "main"))
        self.assertEqual(t["branch"], f"task/{t['id']}-filtr-za-tsinoiu")
        self.assertTrue(Path(t["worktree"]).is_dir())
        run = self.terms.started[0]
        self.assertEqual((run["sid"], run["cwd"], run["new"]), (t["session_id"], t["worktree"], True))
        self.assertIn("від і до", run["prompt"])
        self.assertIn(f"agent-board task review {t['id']}", run["prompt"])
        self.assertFalse(run["prompt"].startswith("-"), "промпт не схожий на ключ claude")

    def test_limit_leaves_rest_todo(self):
        self.terms.free = 1
        ids = [self.tasks.add(str(self.repo), "shop", f"Задача {i}")["id"] for i in range(3)]
        result = self.runner.run(ids)
        self.assertEqual(result["started"], ids[:1])
        self.assertEqual(set(result["errors"]), set(ids[1:]))
        self.assertEqual([self.tasks.get(i)["state"] for i in ids], ["running", "todo", "todo"])
        self.assertIn("уже відкрито", self.tasks.get(ids[1])["error"])
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 2, "зайвих worktree не лишилось")
        self.assertEqual(self.branches(), [self.tasks.get(ids[0])["branch"]], "і зайвих гілок")
        self.terms.free = 2
        self.assertEqual(self.runner.run([ids[1]])["started"], [ids[1]], "повтор після помилки термінала")

    def test_taken_branch_gets_suffix(self):
        t = self.tasks.add(str(self.repo), "shop", "Фільтр")
        git(self.repo, "branch", f"task/{t['id']}-filtr")  # гілка скасованої задачі лишається
        (self.tmp / f"worktrees/shop/{t['id']}-filtr-2").mkdir(parents=True)  # і тека, яку хтось лишив
        self.assertEqual(self.runner.run([t["id"]])["started"], [t["id"]])
        t = self.tasks.get(t["id"])
        self.assertEqual(t["branch"], f"task/{t['id']}-filtr-3")
        self.assertEqual(Path(t["worktree"]).name, f"{t['id']}-filtr-3")

    def test_failed_worktree_can_be_retried(self):
        hook = self.repo / ".git/hooks/post-checkout"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        t = self.tasks.add(str(self.repo), "shop", "Фільтр")
        self.assertIn(t["id"], self.runner.run([t["id"]])["errors"])
        self.assertEqual((self.tasks.get(t["id"])["state"], self.branches(), self.terms.started), ("todo", [], []))
        hook.unlink()
        self.assertEqual(self.runner.run([t["id"]])["started"], [t["id"]])
        self.assertEqual(self.tasks.get(t["id"])["branch"], f"task/{t['id']}-filtr", "без суфікса: стара спроба прибрана")

    def test_only_todo_tasks_run(self):
        t = self.tasks.add(str(self.repo), "shop", "Чернетка", state="draft")
        self.assertIn(t["id"], self.runner.run([t["id"]])["errors"])
        self.assertIn(999, self.runner.run([999])["errors"])
        self.assertEqual(self.terms.started, [])

    def test_folder_without_git_runs_one_at_a_time(self):
        plain = self.tmp / "notes"
        plain.mkdir()
        a, b = (self.tasks.add(str(plain), "notes", n)["id"] for n in ("a", "b"))
        result = self.runner.run([a, b])
        self.assertEqual(result["started"], [a])
        self.assertIn(b, result["errors"])
        self.assertEqual((self.tasks.get(a)["worktree"], self.terms.started[0]["cwd"]), (None, str(plain)))

    def test_prompt_mentions_rules(self):
        p = agent_prompt({"id": 7, "title": "T", "body": "B"}, git=True)
        for text in ("T", "B", "agent-board task review 7", "Коміть"):
            self.assertIn(text, p)
        self.assertTrue(p.startswith("Задача #7"))
        self.assertNotIn("Коміть", agent_prompt({"id": 7, "title": "T", "body": ""}, git=False))

    def test_post_run_validates_ids(self):
        class B:
            scans = bumps = 0
            def scan(self): B.scans += 1
            def bump(self): B.bumps += 1
        for bad in ({}, {"ids": []}, {"ids": ["1"]}, {"ids": [True]}, {"ids": list(range(21))}):
            self.assertEqual(self.runner.post("run", bad, B())[0], 400, bad)
        t = self.tasks.add(str(self.repo), "shop", "a")
        self.assertEqual(self.runner.post("run", {"ids": [t["id"]]}, B()), (200, {"started": [t["id"]], "errors": {}}))
        self.assertEqual((B.scans, B.bumps), (1, 1))
        self.assertEqual(self.runner.post("nope", {}, B())[0], 404)

    def test_report_review_draft_note(self):
        t = self.tasks.add(str(self.repo), "shop", "Задача")
        self.runner.run([t["id"]])
        self.assertEqual(self.runner.report({"id": t["id"], "action": "note", "text": "половина"}), (200, {"ok": True}))
        self.assertEqual((self.tasks.get(t["id"])["state"], self.tasks.get(t["id"])["report"]), ("running", "половина"))
        self.assertEqual(self.runner.report({"id": t["id"], "action": "review", "text": "готово, тести OK"}), (200, {"ok": True}))
        self.assertEqual((self.tasks.get(t["id"])["state"], self.tasks.get(t["id"])["report"]), ("review", "готово, тести OK"))
        self.assertEqual(self.runner.report({"id": t["id"], "action": "review", "text": "ще раз"})[0], 409, "уже не в роботі")
        self.assertEqual(self.runner.report({"id": 999, "action": "review", "text": "x"})[0], 409)
        self.assertEqual(self.runner.report({"id": t["id"], "action": "review", "text": 5})[0], 400)
        status, d = self.runner.report({"action": "draft", "root": str(self.repo), "title": "Нова", "text": "опис"})
        self.assertEqual((status, self.tasks.get(d["id"])["state"], self.tasks.get(d["id"])["project"]), (200, "draft", "shop"))
        self.assertEqual(self.runner.report({"action": "draft", "root": "/elsewhere", "title": "x"})[0], 409)
        self.assertEqual(self.runner.report({"action": "draft", "root": str(self.repo)})[0], 400, "без назви")
        self.assertEqual(self.runner.report({"action": "nope", "id": d["id"]})[0], 409)

    def test_draft_root_resolved_by_board(self):
        other = self.tmp / "blog"
        other.mkdir()
        runner = Runner(self.tasks, self.terms, self.tmp / "worktrees",
                        project_for=lambda root: "blog" if root == str(other) else None)
        status, d = runner.report({"action": "draft", "root": str(other), "title": "Пост"})
        self.assertEqual((status, self.tasks.get(d["id"])["project"]), (200, "blog"))
        self.assertEqual(runner.report({"action": "draft", "root": str(other / "sub"), "title": "x"})[0], 409, "лише корінь проєкту")
