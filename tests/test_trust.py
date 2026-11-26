import json
import tempfile
import unittest
from pathlib import Path

from agent_board import trust
from agent_board.config import DEFAULT_CLAUDE_DIR


class TrustTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.file = self.dir / ".claude.json"
        self.file.write_text(json.dumps({"numStartups": 5, "projects": {"/a": {"hasTrustDialogAccepted": True, "x": 1}}}))

    def read(self):
        return json.loads(self.file.read_text())

    def test_mark_adds_only_trust_and_keeps_everything_else(self):
        trust.mark(self.file, "/wt/1")
        d = self.read()
        self.assertEqual(d["numStartups"], 5)
        self.assertEqual(d["projects"]["/a"], {"hasTrustDialogAccepted": True, "x": 1})
        self.assertEqual(d["projects"]["/wt/1"], {"hasTrustDialogAccepted": True})

    def test_forget_removes_only_our_entry(self):
        trust.mark(self.file, "/wt/1")
        trust.forget(self.file, "/wt/1")
        trust.forget(self.file, "/a/never")
        self.assertEqual(set(self.read()["projects"]), {"/a"})

    def test_missing_or_broken_file_is_left_alone(self):
        missing = self.dir / "none.json"
        trust.mark(missing, "/wt/1")
        self.assertFalse(missing.exists())
        self.file.write_text("{broken")
        trust.mark(self.file, "/wt/1")
        self.assertEqual(self.file.read_text(), "{broken")

    def test_config_file_location(self):
        self.assertEqual(trust.config_file(DEFAULT_CLAUDE_DIR), Path.home() / ".claude.json")
        self.assertEqual(trust.config_file(Path("/x/acc")), Path("/x/acc/.claude.json"))
