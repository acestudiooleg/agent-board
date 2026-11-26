"""Агенти для задач: worktree, стартовий промпт, запуск у терміналі дошки; звіт агента (`agent-board task`);
прийняти зі злиттям / повернути з коментарем / виправити конфлікт / скасувати."""
import logging
import re
import threading
import uuid
from pathlib import Path

from . import worktrees as wt
from .tasks import MAX_BODY, TaskError, Tasks
from .terminal import TerminalError, TerminalsFull

log = logging.getLogger("agent_board")
OUTSIDE = "агент працює в іншому терміналі — закрийте його або заберіть у дошку"
BUSY = ("running", "review", "conflict")  # задача тримає теку без git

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
            f"Коли закінчиш, виконай: agent-board task review {task['id']} \"2–3 речення: що зроблено і як перевірити\"\n"
            "Текст звіту — звичайний текст у подвійних лапках, без символів ` і $.")


def compose_prompt(project: str) -> str:
    """Починається з «Створення задачі»: промпт іде в argv claude, тож не має бути схожим на ключ."""
    return (f"Створення задачі для проєкту «{project}» на дошці. Я продиктую задачу (розпізнавання мови буває з помилками).\n"
            "1. Зрозумій, що треба. Якщо чогось бракує — 1–3 коротких запитання. Код проєкту можна читати, але нічого не змінюй.\n"
            "2. Розпиши задачу: назва до 80 символів; опис — що зробити, критерії готовності, як перевірити. Стисло.\n"
            "3. Покажи мені, а після мого «так» виконай: agent-board task add \"назва\" \"опис\"\n"
            "Текст — у подвійних лапках, без символів ` і $. Кілька задач — кожну окремою командою.\n"
            "Зараз відповідай лише: «Диктуйте задачу» — і чекай.")


class Runner:
    def __init__(self, tasks: Tasks, terminals, worktrees_dir: Path, stop=lambda sid: None, say=lambda sid, cwd, text: None,
                 project_for=lambda root: None, outside=lambda sid: False, trust=lambda path: None, untrust=lambda path: None):
        """stop(sid) — закрити термінал розмови; say(sid, cwd, text) — текст у розмову (TermService);
        project_for(root) — назва проєкту дошки, корінь якого саме root (Board.project_at), інакше None;
        outside(sid) — розмова жива, але не в терміналі дошки (її не зупинити)."""
        self.tasks, self.terminals, self.dir = tasks, terminals, Path(worktrees_dir)
        self.stop, self.say, self.project_for, self.outside = stop, say, project_for, outside
        self.trust, self.untrust = trust, untrust  # позначка «довіряю теці» для Claude Code: worktree щойно створено дошкою
        self._lock = threading.RLock()  # дві вкладки не запустять, не зіллють і не скасують ту саму задачу двічі

    def post(self, action: str, body: dict, board) -> tuple[int, dict]:
        if action == "run":
            ids = body.get("ids")
            if not isinstance(ids, list) or not ids or not all(type(i) is int for i in ids) or len(ids) > 20:
                return 400, {"error": "bad ids"}
            result = self.run(ids)
            board.scan()
            board.bump()
            return 200, result
        if action in ("accept", "fix", "cancel", "return", "restore"):
            tid = body.get("id")
            code, data = {"accept": lambda: self.accept(tid), "fix": lambda: self.fix(tid), "cancel": lambda: self.cancel(tid),
                          "restore": lambda: self.restore(tid),
                          "return": lambda: self.give_back(tid, body.get("text"))}[action]()
            board.scan()
            board.bump()
            return code, data
        if action == "compose":
            folder = board.project_root(body.get("project"))
            if not folder:
                return 400, {"error": "виберіть проєкт угорі"}
            try:
                sid = self.compose(folder["path"], folder["project"])
            except TerminalError as exc:
                return 409, {"error": str(exc), **({"full": True} if isinstance(exc, TerminalsFull) else {})}
            board.bump()
            return 200, {"id": sid, "project": folder["project"], "root": folder["path"]}
        if action == "report":
            code, data = self.report(body)
            if code == 200:
                board.bump()
            return code, data
        return 404, {"error": "not found"}

    def compose(self, root: str, project: str) -> str:
        """«＋ Нова задача»: Claude у корені проєкту, якому ви диктуєте задачу; він додає її командою `agent-board task add`."""
        sid = str(uuid.uuid4())
        self.terminals.start(sid, root, 100, 34, new=True, prompt=compose_prompt(project))
        self.tasks.add_composer(sid, root, project)
        return sid

    def report(self, body: dict) -> tuple[int, dict]:
        """Від `agent-board task`: review / note для задачі в роботі, draft — нова чернетка в корені проєкту дошки."""
        action, text = body.get("action"), body.get("text") or ""
        if not isinstance(text, str) or len(text) > 20000:
            return 400, {"error": "bad text"}
        try:
            if action == "add":
                composer = self.tasks.composers().get(body.get("session")) if isinstance(body.get("session"), str) else None
                if not composer:
                    return 409, {"error": "додавати задачі може лише розмова «＋ Нова задача»"}
                title = body.get("title")
                return 200, {"ok": True, "id": self.tasks.add(composer["root"], composer["project"], title, text)["id"]}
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
            if not isinstance(body.get("session"), str) or body["session"] != task["session_id"]:
                return 409, {"error": "це не ваша задача: звітує лише агент, якого дошка на неї запустила"}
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
                self._failed(tid, errors, str(exc))
            except Exception as exc:  # одна несподівана помилка не має ламати відповідь для решти задач
                log.exception("задача %s: несподівана помилка запуску", tid)
                self._failed(tid, errors, str(exc) or exc.__class__.__name__)
        return {"started": started, "errors": errors}

    def _failed(self, tid: int, errors: dict, text: str) -> None:
        errors[tid] = text
        task = self.tasks.get(tid)
        if task and task["state"] == "todo":
            self.tasks.update(tid, error=text)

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
            self.trust(cwd)
        elif any(t["root"] == root and t["state"] in BUSY for t in self.tasks.list()):
            raise TaskError("тека без git: одночасно лише одна задача в роботі")
        started = False
        try:
            self.terminals.start(sid, cwd, 120, 36, new=True, prompt=agent_prompt(task, git))
            started = True
            self.tasks.update(tid, **fields)  # задачу могли видалити, поки стартував термінал
        except Exception:
            if started:
                self.stop(sid)
            if git:
                try:
                    wt.remove(root, cwd, fields["branch"])
                    self.untrust(cwd)
                except wt.GitError:
                    pass  # показуємо першу помилку
            raise

    # ---------- перевірка ----------
    def _task(self, tid, *states) -> dict:
        task = self.tasks.get(tid) if type(tid) is int else None
        if not task or task["state"] not in states:
            raise TaskError("задача не в тому стані: оновіть сторінку")
        return task

    def accept(self, tid) -> tuple[int, dict]:
        with self._lock:
            try:
                task = self._task(tid, "review")
                if self.outside(task["session_id"]):
                    return 409, {"error": OUTSIDE}
                if not task["branch"]:  # тека без git
                    self.stop(task["session_id"])
                    self.tasks.update(tid, state="done", error=None)
                    return 200, {"ok": True, "result": "done"}
                root, tree = task["root"], task["worktree"]
                if not Path(root).is_dir():
                    return 409, {"error": f"основної теки проєкту немає: {root}"}
                if not wt.is_repo(root):
                    return 409, {"error": f"основна тека проєкту вже не git-репозиторій: {root}"}
                if not tree or not Path(tree).is_dir():
                    return 409, {"error": f"теки worktree немає: {tree} — скасуйте задачу"}
                if wt.dirty(tree, untracked=True):
                    return 409, {"error": "агент не все закомітив — поверніть задачу з коментарем"}
                wt.check_merge(root, task["branch"], task["base_branch"])
                if not wt.ahead(root, task["base_branch"], task["branch"]):
                    return 409, {"error": "агент нічого не закомітив — поверніть задачу з коментарем"}
                self.stop(task["session_id"])  # агент не комітить посеред злиття
                result = wt.merge(root, task["branch"], task["base_branch"])
            except (TaskError, wt.GitError) as exc:
                return 409, {"error": str(exc)}
            if result == "conflict":
                self.tasks.update(tid, state="conflict", error=f"конфлікт злиття з {task['base_branch']}")
                return 200, {"ok": True, "result": "conflict"}
            try:
                wt.remove(root, tree, task["branch"])
                self.untrust(tree)
                error = None
            except wt.GitError as exc:
                error = f"злито, але worktree не прибрано: {exc}"
            self.tasks.update(tid, state="done", error=error)
            return 200, {"ok": True, "result": "merged"}

    def _say(self, tid, states: tuple, text: str, error=None) -> tuple[int, dict]:
        """Текст у розмову агента й задача знову «в роботі». Не вдалося (немає місця на термінал) — стан як був."""
        with self._lock:
            try:
                task = self._task(tid, *states)
                self.say(task["session_id"], task["worktree"] or task["root"], text(task))
            except (TaskError, TerminalError) as exc:
                return 409, {"error": str(exc)}
            self.tasks.update(tid, state="running", error=error)
            return 200, {"ok": True}

    def fix(self, tid) -> tuple[int, dict]:
        return self._say(tid, ("conflict",), lambda t: (
            f"Злиття в {t['base_branch']} дало конфлікт. Зроби rebase своєї гілки на свіжу {t['base_branch']}, "
            f"розв'яжи конфлікти, перевір і знову виконай agent-board task review {t['id']} \"…\""))

    def give_back(self, tid, text) -> tuple[int, dict]:
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_BODY:
            return 400, {"error": f"напишіть коментар (до {MAX_BODY} символів)"}
        return self._say(tid, ("review",), lambda t: text.strip())

    def restore(self, tid) -> tuple[int, dict]:
        """Скасовану задачу — знову в «Зробити». Гілка скасованого запуску лишається; новий запуск візьме іншу назву."""
        with self._lock:
            try:
                task = self._task(tid, "cancelled")
            except TaskError as exc:
                return 409, {"error": str(exc)}
            if task["worktree"] and Path(task["worktree"]).exists():
                return 409, {"error": f"лишився worktree з незакоміченими змінами: {task['worktree']} — приберіть його"}
            self.tasks.update(tid, state="todo", session_id=None, mode=None, branch=None, worktree=None, base_branch=None,
                              report=None, error=None)
            return 200, {"ok": True}

    def cancel(self, tid) -> tuple[int, dict]:
        with self._lock:
            try:
                task = self._task(tid, *BUSY)
            except TaskError as exc:
                return 409, {"error": str(exc)}
            if self.outside(task["session_id"]):
                return 409, {"error": OUTSIDE}
            self.stop(task["session_id"])
            error = None
            if task["worktree"] and Path(task["worktree"]).exists():
                try:
                    if wt.dirty(task["worktree"], untracked=True):
                        error = f"worktree лишено: у ньому незакомічені зміни ({task['worktree']})"
                    else:
                        wt.remove(task["root"], task["worktree"])  # гілку лишаємо
                        self.untrust(task["worktree"])
                except wt.GitError as exc:
                    error = str(exc)
            self.tasks.update(tid, state="cancelled", error=error)
            return 200, {"ok": True}
