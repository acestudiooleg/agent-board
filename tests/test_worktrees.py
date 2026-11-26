import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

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
