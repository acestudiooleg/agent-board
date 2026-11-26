import shutil
import subprocess
import tempfile
import os
import unittest
from pathlib import Path
from unittest import mock

from agent_board import worktrees as wt


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@unittest.skipUnless(shutil.which("git"), "потрібен git")
class WorktreesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "T")
        (self.repo / "a.txt").write_text("1\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "init")
        self.path = self.tmp / "wt/1-x"

    def commit_in(self, cwd, name, text):
        (cwd / name).write_text(text)
        git(cwd, "add", ".")
        git(cwd, "commit", "-qm", name)

    def test_detects_git_and_branch(self):
        self.assertTrue(wt.is_repo(str(self.repo)))
        self.assertFalse(wt.is_repo(str(self.tmp)))
        self.assertEqual(wt.current_branch(str(self.repo)), "main")

    def test_create_merge_cleanup(self):
        wt.create(str(self.repo), "task/1-x", str(self.path), "main")
        self.assertEqual(wt.current_branch(str(self.path)), "task/1-x")
        self.commit_in(self.path, "b.txt", "b\n")
        self.assertEqual(wt.merge(str(self.repo), "task/1-x", "main"), "merged")
        self.assertTrue((self.repo / "b.txt").exists())
        wt.remove(str(self.repo), str(self.path), "task/1-x")
        self.assertFalse(self.path.exists())
        self.assertNotIn("task/1-x", git(self.repo, "branch"))

    def test_conflict_is_aborted(self):
        wt.create(str(self.repo), "task/1-x", str(self.path), "main")
        self.commit_in(self.path, "a.txt", "із задачі\n")
        self.commit_in(self.repo, "a.txt", "з main\n")
        self.assertEqual(wt.merge(str(self.repo), "task/1-x", "main"), "conflict")
        self.assertEqual((self.repo / "a.txt").read_text(), "з main\n")
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_refuses_dirty_or_wrong_branch(self):
        wt.create(str(self.repo), "task/1-x", str(self.path), "main")
        (self.repo / "a.txt").write_text("незакомічене\n")
        with self.assertRaises(wt.GitError):
            wt.merge(str(self.repo), "task/1-x", "main")
        git(self.repo, "checkout", "-q", "--", "a.txt")
        git(self.repo, "checkout", "-qb", "other")
        with self.assertRaises(wt.GitError):
            wt.merge(str(self.repo), "task/1-x", "main")

    def test_dirty_worktree(self):
        wt.create(str(self.repo), "task/1-x", str(self.path), "main")
        self.assertFalse(wt.dirty(str(self.path)))
        (self.path / "a.txt").write_text("змінено\n")
        self.assertTrue(wt.dirty(str(self.path)))
        (self.path / "a.txt").write_text("1\n")
        (self.path / "new.txt").write_text("нове\n")  # невідстежувані файли не рахуються
        self.assertFalse(wt.dirty(str(self.path)))

    def test_bad_create(self):
        with self.assertRaises(wt.GitError):
            wt.create(str(self.repo), "task/1-x", str(self.path), "no-such-branch")
        for bad in ("-x", "a b", "a..b", ""):
            with self.assertRaises(wt.GitError):
                wt.create(str(self.repo), bad, str(self.path), "main")

    def test_conflict_detected_in_any_locale(self):
        wt.create(str(self.repo), "task/1-x", str(self.path), "main")
        self.commit_in(self.path, "a.txt", "із задачі\n")
        self.commit_in(self.repo, "a.txt", "з main\n")
        with mock.patch.dict(os.environ, {"LC_ALL": "uk_UA.UTF-8", "LANGUAGE": "uk"}):
            self.assertEqual(wt.merge(str(self.repo), "task/1-x", "main"), "conflict")

    def test_untracked_overwrite_is_error_not_conflict(self):
        wt.create(str(self.repo), "task/1-x", str(self.path), "main")
        self.commit_in(self.path, "CONFLICT.md", "з задачі\n")
        (self.repo / "CONFLICT.md").write_text("невідстежуваний\n")
        with self.assertRaises(wt.GitError):
            wt.merge(str(self.repo), "task/1-x", "main")
        self.assertEqual((self.repo / "CONFLICT.md").read_text(), "невідстежуваний\n")

    def test_dirty_untracked_option(self):
        (self.repo / "new.txt").write_text("нове\n")
        self.assertFalse(wt.dirty(str(self.repo)))
        self.assertTrue(wt.dirty(str(self.repo), untracked=True))
        (self.repo / ".gitignore").write_text("ign.txt\n")
        git(self.repo, "add", ".gitignore")
        git(self.repo, "commit", "-qm", "ign")
        (self.repo / "new.txt").unlink()
        (self.repo / "ign.txt").write_text("x\n")
        self.assertFalse(wt.dirty(str(self.repo), untracked=True))

    def test_merge_aborted_when_git_times_out(self):
        wt.create(str(self.repo), "task/1-x", str(self.path), "main")
        self.commit_in(self.path, "b.txt", "b\n")
        real, calls = subprocess.run, []

        def fake(argv, **kw):
            calls.append(argv)
            if "merge" in argv and "--abort" not in argv:  # git вбито посеред злиття: MERGE_HEAD лишився
                (self.repo / ".git/MERGE_HEAD").write_text(git(self.path, "rev-parse", "HEAD") + "\n")
                raise subprocess.TimeoutExpired(argv, 1)
            return real(argv, **kw)
        with mock.patch.object(wt.subprocess, "run", fake):
            with self.assertRaises(wt.GitError):
                wt.merge(str(self.repo), "task/1-x", "main")
        self.assertTrue(any("--abort" in a for a in calls))
        self.assertFalse((self.repo / ".git/MERGE_HEAD").exists())

    def test_detached_head_and_head_branch(self):
        git(self.repo, "checkout", "-q", "--detach")
        with self.assertRaises(wt.GitError):
            wt.current_branch(str(self.repo))
        with self.assertRaises(wt.GitError):
            wt.merge(str(self.repo), "HEAD", "main")
        with self.assertRaises(wt.GitError):
            wt.create(str(self.repo), "HEAD", str(self.path), "main")

    def test_branch_exists(self):
        self.assertTrue(wt.branch_exists(str(self.repo), "main"))
        self.assertFalse(wt.branch_exists(str(self.repo), "task/1-x"))

    def test_failed_create_leaves_nothing(self):
        hook = self.repo / ".git/hooks/post-checkout"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        with self.assertRaises(wt.GitError):
            wt.create(str(self.repo), "task/1-x", str(self.path), "main")
        self.assertFalse(self.path.exists(), "теку worktree прибрано")
        self.assertFalse(wt.branch_exists(str(self.repo), "task/1-x"), "гілку прибрано")
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 1)
        hook.unlink()
        wt.create(str(self.repo), "task/1-x", str(self.path), "main")  # повтор не падає на «гілка вже є»
        self.assertTrue(self.path.is_dir())

    def test_create_keeps_existing_branch(self):
        git(self.repo, "branch", "task/1-x")
        with self.assertRaises(wt.GitError):
            wt.create(str(self.repo), "task/1-x", str(self.path), "main")
        self.assertTrue(wt.branch_exists(str(self.repo), "task/1-x"), "чужу гілку не чіпаємо")

    def test_hook_refusal_is_error(self):
        wt.create(str(self.repo), "task/1-x", str(self.path), "main")
        self.commit_in(self.path, "b.txt", "b\n")
        hook = self.repo / ".git/hooks/pre-merge-commit"
        hook.write_text("#!/bin/sh\necho хук не пустив >&2\nexit 1\n")
        hook.chmod(0o755)
        with self.assertRaises(wt.GitError) as ctx:
            wt.merge(str(self.repo), "task/1-x", "main")
        self.assertIn("хук не пустив", str(ctx.exception))
        self.assertNotEqual(subprocess.run(["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=self.repo).returncode, 0, "злиття скасовано")
        self.assertFalse(wt.dirty(str(self.repo)))

    def test_mkdir_error_is_git_error(self):
        with mock.patch("agent_board.worktrees.Path.mkdir", side_effect=PermissionError("заборонено")):
            with self.assertRaises(wt.GitError):
                wt.create(str(self.repo), "task/1-x", str(self.path), "main")
        self.assertFalse(wt.branch_exists(str(self.repo), "task/1-x"))

    def test_does_not_touch_users_merge_or_rebase(self):
        wt.create(str(self.repo), "task/1-x", str(self.path), "main")
        self.commit_in(self.path, "b.txt", "b\n")
        git(self.repo, "checkout", "-qb", "other")
        self.commit_in(self.repo, "c.txt", "c\n")
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "--no-commit", "-s", "ours", "other")  # ваше незавершене злиття, status -uno порожній
        with self.assertRaises(wt.GitError) as ctx:
            wt.merge(str(self.repo), "task/1-x", "main")
        self.assertIn("незавершене", str(ctx.exception))
        self.assertEqual(subprocess.run(["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=self.repo).returncode, 0, "ваше злиття лишилось")
        git(self.repo, "merge", "--abort")
        (self.repo / ".git/rebase-merge").mkdir()
        with self.assertRaises(wt.GitError):
            wt.check_merge(str(self.repo), "task/1-x", "main")
        (self.repo / ".git/rebase-merge").rmdir()
        wt.check_merge(str(self.repo), "task/1-x", "main")

    def test_ahead(self):
        wt.create(str(self.repo), "task/1-x", str(self.path), "main")
        self.assertEqual(wt.ahead(str(self.repo), "main", "task/1-x"), 0)
        self.commit_in(self.path, "b.txt", "b\n")
        self.assertEqual(wt.ahead(str(self.repo), "main", "task/1-x"), 1)
