"""Довіра Claude Code до тек worktree, які створила дошка: без питання «довіряти цій теці?» при старті агента.
Пишемо лише projects[<тека>].hasTrustDialogAccepted у файлі налаштувань Claude Code; решту файлу не чіпаємо."""
import json
import os
import tempfile
import threading
from pathlib import Path

from .config import DEFAULT_CLAUDE_DIR

_lock = threading.Lock()


def config_file(claude_dir: Path) -> Path:
    """~/.claude.json для типової ~/.claude; для іншого CLAUDE_CONFIG_DIR — <тека>/.claude.json."""
    return Path.home() / ".claude.json" if Path(claude_dir) == DEFAULT_CLAUDE_DIR else Path(claude_dir) / ".claude.json"


def _change(file: Path, change) -> None:
    """Перечитує файл безпосередньо перед записом (Claude Code теж його пише) і замінює атомарно.
    Немає файлу чи він не JSON — нічого не робимо."""
    with _lock:
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict) or not change(data.setdefault("projects", {})):
            return
        fd, tmp = tempfile.mkstemp(dir=file.parent, prefix=".claude.json.board-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                json.dump(data, out, ensure_ascii=False, indent=2)
            os.chmod(tmp, file.stat().st_mode & 0o777)
            os.replace(tmp, file)
        except OSError:
            Path(tmp).unlink(missing_ok=True)


def mark(file: Path, path: str) -> None:
    def change(projects):
        entry = projects.setdefault(path, {})
        if entry.get("hasTrustDialogAccepted") is True:
            return False
        entry["hasTrustDialogAccepted"] = True
        return True
    _change(file, change)


def forget(file: Path, path: str) -> None:
    _change(file, lambda projects: projects.pop(path, None) is not None)
