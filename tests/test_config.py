import os
import tempfile
import unittest
from pathlib import Path

from agent_board.config import Config, ConfigError, load_config

ROOT = Path(__file__).resolve().parent.parent


class LoadConfigTest(unittest.TestCase):
    def test_defaults_when_file_missing(self):
        cfg = load_config(Path("/nonexistent/config.toml"))
        self.assertEqual((cfg.port, cfg.max_age_days, cfg.board_name), (8091, 14, "Свої"))
        self.assertEqual(cfg.families, [])
        self.assertTrue(cfg.summary_enabled)
        self.assertEqual(cfg.summary_per_hour, 20)
        self.assertEqual(cfg.summary_exclude_families, [])
        self.assertEqual(cfg.config_dir_env(), "")
        for flag in ("--no-session-persistence", "--setting-sources", "--strict-mcp-config", "--disable-slash-commands"):
            self.assertIn(flag, cfg.summary_command)

    def test_reads_board_families_and_projects(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.toml"
            path.write_text(
                '[board]\nboard_name = "Робота"\nport = 9000\nmax_age_days = 3\n'
                'claude_dir = "~/.claude-work"\nsummary_exclude_families = []\nsummary_exclude_paths = ["~/server/acme/"]\n'
                '[[family]]\nname = "Магазин"\nicon = "🛒"\nprojects = ["shop-bot"]\n'
                '[[project]]\npath = "~/studio/"\nname = "studio"\n',
                encoding="utf-8",
            )
            with self.assertLogs("agent_board", level="WARNING"):  # чужа claude_dir → Haiku вимкнено
                cfg = load_config(path)
        self.assertEqual((cfg.board_name, cfg.port, cfg.max_age_days), ("Робота", 9000, 3))
        self.assertFalse(cfg.summary_enabled)
        self.assertEqual(cfg.claude_dir, Path.home() / ".claude-work")
        self.assertEqual(cfg.config_dir_env(), str(Path.home() / ".claude-work"))
        self.assertEqual(cfg.summary_exclude_families, [])
        self.assertEqual(cfg.summary_exclude_paths, [str(Path.home() / "server/acme")])
        self.assertEqual((cfg.families[0].name, cfg.families[0].icon, cfg.families[0].projects),
                         ("Магазин", "🛒", ["shop-bot"]))
        self.assertEqual(cfg.project_paths, [(str(Path.home() / "studio"), "studio")])

    def test_env_overrides(self):
        env = {"AGENT_BOARD_CLAUDE_DIR": "/tmp/fake-claude", "AGENT_BOARD_DB": "/tmp/fake.db",
               "AGENT_BOARD_NO_SUMMARY": "1"}
        os.environ.update(env)
        try:
            cfg = load_config(None)
        finally:
            for key in env:
                del os.environ[key]
        self.assertEqual(cfg.claude_dir, Path("/tmp/fake-claude"))
        self.assertEqual(cfg.db_path, Path("/tmp/fake.db"))
        self.assertFalse(cfg.summary_enabled)

    def test_foreign_claude_dir_forces_haiku_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.toml"
            path.write_text('[board]\nclaude_dir = "~/.claude-work"\nsummary_enabled = true\n', encoding="utf-8")
            with self.assertLogs("agent_board", level="WARNING"):
                cfg = load_config(path)
        self.assertFalse(cfg.summary_enabled)

    def test_example_configs_parse(self):
        personal = load_config(ROOT / "config.example.toml")
        work = load_config(ROOT / "config.work.example.toml")
        self.assertNotEqual(personal.port, work.port)
        self.assertNotEqual(personal.db_path, work.db_path)
        self.assertNotEqual(work.claude_dir, Path.home() / ".claude")
        self.assertFalse(work.summary_enabled)
        self.assertTrue(personal.summary_enabled)
        self.assertEqual((personal.summary_exclude_families, work.planet), (["Work"], "mars"))
        self.assertIn(str(Path.home() / "work"), personal.summary_exclude_paths)

    def test_terminal_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.toml"
            path.write_text("[board]\nmax_terminals = 20\nclose_archived_after = 0\n")
            cfg = load_config(path)
        self.assertEqual((cfg.max_terminals, cfg.close_archived_after), (20, 0))
        self.assertEqual((Config().max_terminals, Config().close_archived_after), (12, 300))


TOKEN = "Zq3-robochyi_token_0123456789"


class TailnetConfigTest(unittest.TestCase):
    """Робоча дошка: лише Tailscale, з окремим токеном; lan відхиляється на старті."""

    def write(self, tmp: str, board: str, token: str | None = TOKEN) -> Path:
        root = Path(tmp)
        if token is not None:
            (root / "work.token").write_text(token + "\n", encoding="utf-8")
        path = root / "config.work.toml"
        path.write_text(f"[board]\nport = 8092\nclaude_dir = \"~/.claude-work\"\nsummary_enabled = false\n{board}\n", encoding="utf-8")
        return path

    def test_tailnet_config_loads_with_token_and_host_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, 'host = "100.70.229.15"\ntailnet_only = true\naccess_token_file = "' + tmp + '/work.token"')
            cfg = load_config(path)
        self.assertEqual((cfg.host, cfg.tailnet_only, cfg.access_token), ("100.70.229.15", True, TOKEN))
        self.assertIn("100.70.229.15:8092", cfg.allowed_hosts)

    def test_lan_and_loopback_only_hosts_are_rejected(self):
        for host in ("0.0.0.0", "192.168.2.100", "127.0.0.1", "fedora", "::"):
            with self.subTest(host=host), tempfile.TemporaryDirectory() as tmp:
                path = self.write(tmp, f'host = "{host}"\ntailnet_only = true\naccess_token_file = "{tmp}/work.token"')
                with self.assertRaisesRegex(ConfigError, "lan для цієї дошки заборонено"):
                    load_config(path)

    def test_tailnet_requires_token_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, 'host = "100.70.229.15"\ntailnet_only = true', token=None)
            with self.assertRaisesRegex(ConfigError, "потрібен access_token_file"):
                load_config(path)

    def test_short_or_missing_token_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            short = self.write(tmp, f'access_token_file = "{tmp}/work.token"', token="abc")
            with self.assertRaisesRegex(ConfigError, "щонайменше 20 символів"):
                load_config(short)
            missing = Path(tmp) / "config.toml"
            missing.write_text(f'[board]\naccess_token_file = "{tmp}/none.token"\n', encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "не читається"):
                load_config(missing)

    def test_without_tailnet_lan_host_still_allowed_for_personal_board(self):
        cfg = load_config(Path("/nonexistent/config.toml"))
        self.assertFalse(cfg.tailnet_only)
        self.assertEqual(cfg.access_token, "")


if __name__ == "__main__":
    unittest.main()
