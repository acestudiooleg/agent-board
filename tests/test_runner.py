import shutil
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from agent_board import worktrees as wt
from agent_board.runner import Runner, agent_prompt, slug
from agent_board.tasks import Tasks
from tests.test_worktrees import git


class FakeTerminals:
    def __init__(self, free=12):
        self.started, self.free, self.on_start = [], free, None

    def start(self, sid, cwd, cols=120, rows=36, new=False, prompt="", env=None):
        from agent_board.terminal import TerminalsFull
        if len(self.started) >= self.free:
            raise TerminalsFull("уже відкрито")
        self.started.append({"sid": sid, "cwd": cwd, "new": new, "prompt": prompt, "env": env or {}})
        if self.on_start:
            self.on_start(sid)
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
        self.stopped, self.said = [], []
        self.runner = Runner(self.tasks, self.terms, self.tmp / "worktrees",
                             stop=self.stopped.append, say=lambda sid, cwd, text: self.said.append((sid, cwd, text)),
                             outside=lambda sid: sid in self.outside)
        self.outside = set()

    def branches(self):
        return git(self.repo, "branch", "--list", "task/*", "--format=%(refname:short)").split()

    def test_compose_starts_claude_and_remembers_session(self):
        sid = self.runner.compose(str(self.repo), "shop")
        run = self.terms.started[0]
        self.assertEqual((run["sid"], run["cwd"], run["new"]), (sid, str(self.repo), True))
        self.assertTrue(run["prompt"].startswith("Створення задачі"))
        self.assertIn("agent-board task add", run["prompt"])
        self.assertIn("shop", run["prompt"])
        self.assertEqual(self.tasks.composers(), {sid: {"root": str(self.repo), "project": "shop"}})

    def test_composer_adds_todo_task(self):
        sid = self.runner.compose(str(self.repo), "shop")
        code, data = self.runner.report({"action": "add", "session": sid, "title": "Фільтр за ціною", "text": "що зробити"})
        self.assertEqual(code, 200)
        t = self.tasks.get(data["id"])
        self.assertEqual((t["state"], t["root"], t["project"], t["body"]), ("todo", str(self.repo), "shop", "що зробити"))

    def test_only_composer_session_may_add(self):
        self.runner.compose(str(self.repo), "shop")
        for session in ("other", "", None, 5):
            self.assertEqual(self.runner.report({"action": "add", "session": session, "title": "x"})[0], 409, session)
        self.assertEqual(self.tasks.list(), [])

    def test_restore_cancelled_to_todo(self):
        t = self.tasks.add(str(self.repo), "shop", "Задача")
        self.runner.run([t["id"]])
        self.runner.cancel(t["id"])
        self.assertEqual(self.runner.restore(t["id"]), (200, {"ok": True}))
        t2 = self.tasks.get(t["id"])
        self.assertEqual((t2["state"], t2["session_id"], t2["branch"], t2["worktree"], t2["mode"]), ("todo", None, None, None, None))
        self.assertEqual(self.runner.restore(t["id"])[0], 409, "уже не скасована")
        self.assertEqual(self.runner.run([t["id"]])["started"], [t["id"]], "можна запустити знову: нова гілка з суфіксом")

    def test_restore_refuses_while_dirty_worktree_left(self):
        t = self.tasks.add(str(self.repo), "shop", "Задача")
        self.runner.run([t["id"]])
        Path(self.tasks.get(t["id"])["worktree"], "a.txt").write_text("незакомічене\n")
        self.runner.cancel(t["id"])
        code, data = self.runner.restore(t["id"])
        self.assertEqual(code, 409)
        self.assertIn("worktree", data["error"])

    def test_worktree_is_trusted_before_start_and_forgotten_after_cleanup(self):
        trusted, forgotten = [], []
        self.runner.trust, self.runner.untrust = trusted.append, forgotten.append
        self.terms.on_start = lambda sid: self.assertEqual(len(trusted), 1, "довіра — до запуску Claude")
        t = self.tasks.add(str(self.repo), "shop", "Задача")
        self.runner.run([t["id"]])
        wtp = self.tasks.get(t["id"])["worktree"]
        self.assertEqual(trusted, [wtp])
        self.runner.cancel(t["id"])
        self.assertEqual(forgotten, [wtp])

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

    def test_unexpected_error_is_reported_per_task(self):
        a = self.tasks.add(str(self.repo), "shop", "Перша")
        b = self.tasks.add(str(self.repo), "shop", "Друга")
        real = self.runner._run_one
        def flaky(tid):
            if tid == a["id"]:
                raise ValueError("несподівано")
            return real(tid)
        self.runner._run_one = flaky
        with self.assertLogs("agent_board", "ERROR"):
            result = self.runner.run([a["id"], b["id"]])
        self.assertEqual(result, {"started": [b["id"]], "errors": {a["id"]: "несподівано"}})
        self.assertEqual((self.tasks.get(a["id"])["state"], self.tasks.get(a["id"])["error"]), ("todo", "несподівано"))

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

    def test_any_failure_after_start_cleans_up(self):
        t = self.tasks.add(str(self.repo), "shop", "Фільтр")
        self.terms.on_start = lambda sid: self.tasks.delete(t["id"])  # задачу видалили, поки стартував термінал
        result = self.runner.run([t["id"]])
        self.assertIn(t["id"], result["errors"])
        self.assertEqual(self.stopped, [self.terms.started[0]["sid"]], "запущений термінал закрито")
        self.assertEqual((self.branches(), len(git(self.repo, "worktree", "list").splitlines())), ([], 1))
        t = self.tasks.add(str(self.repo), "shop", "Інша")
        self.terms.on_start = lambda sid: (_ for _ in ()).throw(RuntimeError("збій"))
        with self.assertLogs("agent_board", "ERROR"):
            result = self.runner.run([t["id"]])
        self.assertEqual(result["errors"], {t["id"]: "збій"})
        self.assertEqual((self.branches(), self.tasks.get(t["id"])["state"]), ([], "todo"), "і після непередбаченої помилки")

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
        for state in ("review", "conflict"):
            self.tasks.update(a, state=state)
            self.assertIn(b, self.runner.run([b])["errors"], f"задача в «{state}» теж тримає теку")
        self.tasks.update(a, state="done")
        self.assertEqual(self.runner.run([b])["started"], [b])

    def test_prompt_mentions_rules(self):
        p = agent_prompt({"id": 7, "title": "T", "body": "B"}, git=True)
        for text in ("T", "B", "agent-board task review 7", "Коміть"):
            self.assertIn(text, p)
        self.assertTrue(p.startswith("Задача #7"))
        self.assertIn("без символів ` і $", p, "бектики в подвійних лапках bash підставив би як команду")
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
        sid = self.tasks.get(t["id"])["session_id"]
        for bad in ({}, {"session": "чужа"}, {"session": 5}):
            self.assertEqual(self.runner.report({"id": t["id"], "action": "review", "text": "x", **bad})[0], 409, bad)
        self.assertEqual(self.tasks.get(t["id"])["state"], "running", "звіт лише від свого агента")
        self.assertEqual(self.runner.report({"id": t["id"], "action": "note", "text": "половина", "session": sid}), (200, {"ok": True}))
        self.assertEqual((self.tasks.get(t["id"])["state"], self.tasks.get(t["id"])["report"]), ("running", "половина"))
        self.assertEqual(self.runner.report({"id": t["id"], "action": "review", "text": "готово, тести OK", "session": sid}), (200, {"ok": True}))
        self.assertEqual((self.tasks.get(t["id"])["state"], self.tasks.get(t["id"])["report"]), ("review", "готово, тести OK"))
        self.assertEqual(self.runner.report({"id": t["id"], "action": "review", "text": "ще раз", "session": sid})[0], 409, "уже не в роботі")
        self.assertEqual(self.runner.report({"id": 999, "action": "review", "text": "x"})[0], 409)
        self.assertEqual(self.runner.report({"id": t["id"], "action": "review", "text": 5, "session": sid})[0], 400)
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

    def review(self, tid):
        sid = self.tasks.get(tid)["session_id"]
        self.assertEqual(self.runner.report({"id": tid, "action": "review", "text": "ok", "session": sid})[0], 200)

    def started(self, title="Задача"):
        t = self.tasks.add(str(self.repo), "shop", title)
        self.runner.run([t["id"]])
        return self.tasks.get(t["id"])

    def finish(self, t, name="b.txt", text="b\n"):
        Path(t["worktree"], name).write_text(text)
        git(t["worktree"], "add", ".")
        git(t["worktree"], "commit", "-qm", name)
        self.review(t["id"])

    def test_accept_merges_and_cleans(self):
        t = self.started()
        self.finish(t)
        self.assertEqual(self.runner.accept(t["id"]), (200, {"ok": True, "result": "merged"}))
        t2 = self.tasks.get(t["id"])
        self.assertEqual((t2["state"], t2["error"]), ("done", None))
        self.assertTrue((self.repo / "b.txt").exists())
        self.assertFalse(Path(t["worktree"]).exists())
        self.assertEqual(self.branches(), [], "злиту гілку прибрано")
        self.assertEqual(self.stopped, [t["session_id"]])

    def test_accept_merged_but_worktree_left(self):
        t = self.started()
        self.finish(t)
        with mock.patch("agent_board.worktrees.remove", side_effect=wt.GitError("зайнято")):
            self.assertEqual(self.runner.accept(t["id"]), (200, {"ok": True, "result": "merged"}))
        t2 = self.tasks.get(t["id"])
        self.assertEqual(t2["state"], "done")
        self.assertIn("worktree не прибрано", t2["error"])

    def test_accept_conflict_and_fix(self):
        t = self.started()
        self.finish(t, "a.txt", "із задачі\n")
        (self.repo / "a.txt").write_text("з main\n")
        git(self.repo, "commit", "-qam", "main")
        self.assertEqual(self.runner.accept(t["id"])[1]["result"], "conflict")
        self.assertEqual(self.tasks.get(t["id"])["state"], "conflict")
        self.assertEqual(self.stopped, [t["session_id"]], "агента зупинено до злиття; fix продовжить розмову")
        self.assertEqual(self.runner.fix(t["id"]), (200, {"ok": True}))
        self.assertEqual(self.tasks.get(t["id"])["state"], "running")
        self.assertIn("rebase", self.said[-1][2])
        self.assertEqual(self.said[-1][1], t["worktree"])
        self.assertEqual(self.runner.fix(t["id"])[0], 409, "уже не конфлікт")

    def test_accept_refusals_change_nothing(self):
        t = self.started()
        self.assertEqual(self.runner.accept(t["id"])[0], 409, "ще в роботі")
        self.finish(t)
        Path(t["worktree"], "a.txt").write_text("незакомічене\n")
        code, data = self.runner.accept(t["id"])
        self.assertEqual((code, self.tasks.get(t["id"])["state"]), (409, "review"))
        self.assertIn("закоміт", data["error"])
        git(t["worktree"], "checkout", "--", "a.txt")
        Path(t["worktree"], "new.txt").write_text("невідстежуваний\n")
        self.assertEqual(self.runner.accept(t["id"])[0], 409, "новий файл, який агент не додав у git")
        self.assertEqual((self.tasks.get(t["id"])["state"], self.stopped), ("review", []))
        self.assertEqual(self.runner.accept(999)[0], 409)
        self.assertEqual(self.runner.accept("1")[0], 409)

    def test_accept_main_checkout_gone(self):
        t = self.started()
        self.finish(t)
        shutil.rmtree(self.repo / ".git")
        code, data = self.runner.accept(t["id"])
        self.assertEqual((code, self.tasks.get(t["id"])["state"]), (409, "review"))
        self.assertIn("не git", data["error"])
        shutil.rmtree(self.repo)
        self.assertIn("немає", self.runner.accept(t["id"])[1]["error"])

    def test_accept_hook_refusal_is_error_not_conflict(self):
        t = self.started()
        self.finish(t)
        hook = self.repo / ".git/hooks/pre-merge-commit"
        hook.write_text("#!/bin/sh\necho хук не пустив >&2\nexit 1\n")
        hook.chmod(0o755)
        code, data = self.runner.accept(t["id"])
        self.assertEqual((code, self.tasks.get(t["id"])["state"]), (409, "review"))
        self.assertIn("хук не пустив", data["error"])
        self.assertFalse((self.repo / "b.txt").exists())

    def test_accept_folder_without_git(self):
        plain = self.tmp / "notes"
        plain.mkdir()
        t = self.tasks.add(str(plain), "notes", "a")
        self.runner.run([t["id"]])
        self.review(t["id"])
        self.assertEqual(self.runner.accept(t["id"]), (200, {"ok": True, "result": "done"}))
        self.assertEqual(self.tasks.get(t["id"])["state"], "done")

    def test_return_with_comment(self):
        t = self.started()
        self.finish(t)
        self.assertEqual(self.runner.give_back(t["id"], "  додай тест ")[0], 200)
        self.assertEqual(self.tasks.get(t["id"])["state"], "running")
        self.assertEqual(self.said[-1], (t["session_id"], t["worktree"], "додай тест"))
        self.assertEqual(self.runner.give_back(t["id"], "ще")[0], 409, "уже в роботі")
        self.tasks.update(t["id"], state="review")
        for bad in ("", "   ", None, "x" * 6001):
            self.assertEqual(self.runner.give_back(t["id"], bad)[0], 400, bad)

    def test_return_when_terminal_fails_keeps_review(self):
        from agent_board.terminal import TerminalsFull
        t = self.started()
        self.finish(t)
        def full(*a):
            raise TerminalsFull("уже відкрито 12")
        self.runner.say = full
        code, data = self.runner.give_back(t["id"], "додай тест")
        self.assertEqual((code, self.tasks.get(t["id"])["state"]), (409, "review"))
        self.assertIn("уже відкрито", data["error"])

    def test_cancel(self):
        t = self.started()
        self.assertEqual(self.runner.cancel(t["id"])[0], 200)
        t2 = self.tasks.get(t["id"])
        self.assertEqual((t2["state"], t2["error"]), ("cancelled", None))
        self.assertFalse(Path(t["worktree"]).exists(), "чистий worktree прибрано")
        self.assertIn(t["branch"], self.branches(), "гілка лишилась")
        self.assertEqual(self.stopped, [t["session_id"]])
        self.assertEqual(self.runner.cancel(t["id"])[0], 409)

    def test_cancel_keeps_dirty_worktree(self):
        for change in ("a.txt", "new.txt"):  # змінений і невідстежуваний файл
            t = self.started(change)
            Path(t["worktree"], change).write_text("незакомічене\n")
            self.assertEqual(self.runner.cancel(t["id"])[0], 200)
            self.assertTrue(Path(t["worktree"]).exists(), change)
            self.assertIn("незакомічені", self.tasks.get(t["id"])["error"])

    def test_post_actions(self):
        class B:
            def scan(self): pass
            def bump(self): pass
        t = self.started()
        self.finish(t)
        self.assertEqual(self.runner.post("return", {"id": t["id"], "text": "ще тест"}, B())[0], 200)
        self.review(t["id"])
        self.assertEqual(self.runner.post("accept", {"id": t["id"]}, B()), (200, {"ok": True, "result": "merged"}))
        self.assertEqual(self.runner.post("cancel", {"id": t["id"]}, B())[0], 409)
        self.assertEqual(self.runner.post("fix", {"id": t["id"]}, B())[0], 409)

    def test_accept_empty_branch(self):
        t = self.started()
        self.review(t["id"])
        code, data = self.runner.accept(t["id"])
        self.assertEqual((code, self.tasks.get(t["id"])["state"], self.stopped), (409, "review", []))
        self.assertIn("нічого не закомітив", data["error"])

    def test_stop_comes_right_before_merge(self):
        t = self.started()
        self.finish(t)
        git(self.repo, "checkout", "-qb", "other")
        self.assertEqual(self.runner.accept(t["id"])[0], 409, "основна тека не на тій гілці")
        self.assertEqual(self.stopped, [], "відмова до злиття агента не зупиняє")
        git(self.repo, "checkout", "-q", "main")
        order = []
        self.runner.stop = lambda sid: order.append(("stop", wt.branch_exists(str(self.repo), t["branch"]), (self.repo / "b.txt").exists()))
        self.assertEqual(self.runner.accept(t["id"])[1]["result"], "merged")
        self.assertEqual(order, [("stop", True, False)], "зупинено до злиття")

    def test_agent_outside_board_blocks_accept_and_cancel(self):
        t = self.started()
        self.finish(t)
        self.outside.add(t["session_id"])
        for action in (self.runner.accept, self.runner.cancel):
            code, data = action(t["id"])
            self.assertEqual((code, self.tasks.get(t["id"])["state"]), (409, "review"))
            self.assertIn("в іншому терміналі", data["error"])
        self.assertEqual(self.stopped, [])
        self.outside.clear()
        self.assertEqual(self.runner.accept(t["id"])[1]["result"], "merged")
