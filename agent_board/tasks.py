"""Задачі проєктів у базі дошки. Без git і процесів: лише дані."""
import sqlite3
import threading
import time
from pathlib import Path

STATES = ("draft", "todo", "running", "review", "conflict", "done", "cancelled")
FINISHED = ("done", "cancelled")
FIELDS = ("title", "body", "state", "session_id", "mode", "branch", "worktree", "base_branch", "report", "error")
COLUMNS = ("id", "root", "project", *FIELDS, "created", "updated")
MAX_TITLE, MAX_BODY = 300, 6000  # опис іде в команду tmux (ліміт ≈16 КБ, кирилиця — 2 байти на літеру)


class TaskError(Exception):
    pass


class Tasks:
    def __init__(self, path: Path):
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, root TEXT NOT NULL, project TEXT NOT NULL,"
                " title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '', state TEXT NOT NULL, session_id TEXT, mode TEXT,"
                " branch TEXT, worktree TEXT, base_branch TEXT, report TEXT, error TEXT,"
                " created REAL NOT NULL, updated REAL NOT NULL)")
            # розмови «＋ Нова задача»: Claude, що розписує надиктовану задачу й додає її в список
            self._db.execute("CREATE TABLE IF NOT EXISTS composers(session_id TEXT PRIMARY KEY, root TEXT NOT NULL,"
                             " project TEXT NOT NULL, created REAL NOT NULL)")

    def close(self) -> None:
        self._db.close()

    @staticmethod
    def _check(title=None, body=None, state=None) -> None:
        if title is not None and (not isinstance(title, str) or not title.strip() or len(title) > MAX_TITLE):
            raise TaskError(f"назва задачі: 1–{MAX_TITLE} символів")
        if body is not None and (not isinstance(body, str) or len(body) > MAX_BODY):
            raise TaskError(f"опис задачі: до {MAX_BODY} символів")
        if state is not None and state not in STATES:
            raise TaskError(f"невідомий стан {state}")

    def _row(self, task_id: int) -> dict | None:
        row = self._db.execute(f"SELECT {', '.join(COLUMNS)} FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return dict(zip(COLUMNS, row)) if row else None

    def get(self, task_id: int) -> dict | None:
        with self._lock:
            return self._row(task_id)

    def add(self, root: str, project: str, title: str, body: str = "", state: str = "todo") -> dict:
        self._check(title, body, state)
        now = time.time()
        with self._lock, self._db:
            cur = self._db.execute("INSERT INTO tasks(root, project, title, body, state, created, updated) VALUES (?, ?, ?, ?, ?, ?, ?)",
                                   (root, project, title.strip(), body, state, now, now))
            return self._row(cur.lastrowid)

    def update(self, task_id: int, **fields) -> dict:
        if not fields or any(k not in FIELDS for k in fields):
            raise TaskError("невідоме поле задачі")
        self._check(fields.get("title"), fields.get("body"), fields.get("state"))
        with self._lock, self._db:
            sets = ", ".join(f"{k} = ?" for k in fields)
            cur = self._db.execute(f"UPDATE tasks SET {sets}, updated = ? WHERE id = ?", (*fields.values(), time.time(), task_id))
            if not cur.rowcount:
                raise TaskError("немає такої задачі")
            return self._row(task_id)

    def move(self, task_id: int, root: str, project: str) -> dict:
        """До іншого проєкту — лише задача, яку ще не запускали: у задачі в роботі вже є гілка й worktree старого репозиторію."""
        with self._lock, self._db:
            row = self._row(task_id)
            if not row:
                raise TaskError("немає такої задачі")
            if row["state"] not in ("draft", "todo"):
                raise TaskError("перенести можна лише задачу, яку ще не запускали")
            self._db.execute("UPDATE tasks SET root = ?, project = ?, updated = ? WHERE id = ?", (root, project, time.time(), task_id))
            return self._row(task_id)

    def delete(self, task_id: int) -> None:
        with self._lock, self._db:
            row = self._row(task_id)
            if not row:
                raise TaskError("немає такої задачі")
            if row["state"] not in ("draft", "todo", *FINISHED):
                raise TaskError("задача в роботі: спершу скасуйте її")
            self._db.execute("DELETE FROM tasks WHERE id = ?", (task_id,))

    def add_composer(self, session_id: str, root: str, project: str) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO composers VALUES (?, ?, ?, ?)", (session_id, root, project, time.time()))

    def composers(self) -> dict[str, dict]:
        with self._lock:
            rows = self._db.execute("SELECT session_id, root, project FROM composers").fetchall()
        return {sid: {"root": root, "project": project} for sid, root, project in rows}

    def list(self, max_age_days: float | None = None, now: float | None = None) -> list[dict]:
        with self._lock:
            rows = [dict(zip(COLUMNS, r)) for r in self._db.execute(f"SELECT {', '.join(COLUMNS)} FROM tasks ORDER BY id")]
        if max_age_days is None:
            return rows
        edge = (time.time() if now is None else now) - max_age_days * 86400
        return [r for r in rows if r["state"] not in FINISHED or r["updated"] >= edge]
