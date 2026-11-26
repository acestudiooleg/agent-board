"""Агенти для задач: worktree, стартовий промпт, запуск у терміналі дошки; звіт агента (`agent-board task`)."""
import re
import threading
import uuid
from pathlib import Path

from . import worktrees as wt
from .tasks import TaskError, Tasks
from .terminal import TerminalError

TRANSLIT = dict(zip("абвгґдеєжзиіїйклмнопрстуфхцчшщьюяыэё",
                    ["a", "b", "v", "h", "g", "d", "e", "ie", "zh", "z", "y", "i", "i", "i", "k", "l", "m", "n", "o", "p", "r", "s",
                     "t", "u", "f", "kh", "ts", "ch", "sh", "shch", "", "iu", "ia", "y", "e", "e"]))


def slug(title: str) -> str:
    text = "".join(TRANSLIT.get(ch, ch) for ch in title.lower())
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:40].strip("-") or "task"


def agent_prompt(task: dict, git: bool) -> str:
    """Починається з «Задача #…»: промпт іде в argv claude, тож не має бути схожим на ключ."""
    rules = ("Працюй лише в цій теці. Коміть зміни у поточну гілку невеликими комітами. Не зливай гілку й не пуш.\n"
             if git else "Працюй лише в цій теці.\n")
    return (f"Задача #{task['id']} з дошки: {task['title']}\n\n{task['body'] or ''}\n\n{rules}"
            "Якщо потрібне моє рішення — спитай тут, у розмові.\n"
            f"Коли закінчиш, виконай: agent-board task review {task['id']} \"2–3 речення: що зроблено і як перевірити\"")


class Runner:
    def __init__(self, tasks: Tasks, terminals, worktrees_dir: Path, project_for=lambda root: None):
        """project_for(root) — назва проєкту дошки, корінь якого саме root (Board.project_at), інакше None."""
        self.tasks, self.terminals, self.dir, self.project_for = tasks, terminals, Path(worktrees_dir), project_for
        self._lock = threading.Lock()  # дві вкладки не запустять ту саму задачу двічі

    def post(self, action: str, body: dict, board) -> tuple[int, dict]:
        if action == "run":
            ids = body.get("ids")
            if not isinstance(ids, list) or not ids or not all(type(i) is int for i in ids) or len(ids) > 20:
                return 400, {"error": "bad ids"}
            result = self.run(ids)
            board.scan()
            board.bump()
            return 200, result
        if action == "report":
            code, data = self.report(body)
            if code == 200:
                board.bump()
            return code, data
        return 404, {"error": "not found"}

    def report(self, body: dict) -> tuple[int, dict]:
        """Від `agent-board task`: review / note для задачі в роботі, draft — нова чернетка в корені проєкту дошки."""
        action, text = body.get("action"), body.get("text") or ""
        if not isinstance(text, str) or len(text) > 20000:
            return 400, {"error": "bad text"}
        try:
            if action == "draft":
                root, title = body.get("root"), body.get("title")
                if not isinstance(root, str) or not isinstance(title, str):
                    return 400, {"error": "bad request"}
                project = next((t["project"] for t in self.tasks.list() if t["root"] == root), None) or self.project_for(root)
                if not project:
                    return 409, {"error": "ця тека не проєкт дошки — запустіть команду в корені проєкту"}
                return 200, {"ok": True, "id": self.tasks.add(root, project, title, text, state="draft")["id"]}
            task = self.tasks.get(body["id"]) if type(body.get("id")) is int else None
            if not task or task["state"] != "running":
                return 409, {"error": "задача не в роботі"}
            if action == "review":
                self.tasks.update(task["id"], state="review", report=text)
            elif action == "note":
                self.tasks.update(task["id"], report=text)
            else:
                return 400, {"error": "bad action"}
        except TaskError as exc:
            return 400, {"error": str(exc)}
        return 200, {"ok": True}

    def run(self, ids: list[int]) -> dict:
        started, errors = [], {}
        for tid in ids:
            try:
                with self._lock:
                    self._run_one(tid)
                started.append(tid)
            except (TaskError, wt.GitError, TerminalError) as exc:
                errors[tid] = str(exc)
                task = self.tasks.get(tid)
                if task and task["state"] == "todo":
                    self.tasks.update(tid, error=str(exc))
        return {"started": started, "errors": errors}

    def _free_name(self, root: str, tid: int, title: str) -> tuple[str, str]:
        """Гілка й тека worktree, яких ще немає: скасування лишає гілку, тож повтор бере -2, -3…"""
        base = f"{tid}-{slug(title)}"
        for n in range(1, 100):
            name = base if n == 1 else f"{base}-{n}"
            path = self.dir / Path(root).name / name
            if not wt.branch_exists(root, f"task/{name}") and not path.exists():
                return f"task/{name}", str(path)
        raise TaskError("немає вільної назви гілки для задачі")

    def _run_one(self, tid: int) -> None:
        task = self.tasks.get(tid)
        if not task or task["state"] != "todo":
            raise TaskError("запускаються лише задачі «Зробити»")
        root, sid = task["root"], str(uuid.uuid4())
        if not Path(root).is_dir():
            raise TaskError(f"теки проєкту немає: {root}")
        git = wt.is_repo(root)
        fields = {"state": "running", "mode": "agent", "session_id": sid, "error": None, "report": None}
        cwd = root
        if git:
            base = wt.current_branch(root)
            branch, cwd = self._free_name(root, tid, task["title"])
            wt.create(root, branch, cwd, base)
            fields.update(branch=branch, worktree=cwd, base_branch=base)
        elif any(t["root"] == root and t["state"] == "running" for t in self.tasks.list()):
            raise TaskError("тека без git: одночасно лише одна задача в роботі")
        try:
            self.terminals.start(sid, cwd, 120, 36, new=True, prompt=agent_prompt(task, git))
        except TerminalError:
            if git:
                try:
                    wt.remove(root, cwd, fields["branch"])
                except wt.GitError:
                    pass  # показуємо першу помилку — термінала
            raise
        self.tasks.update(tid, **fields)
