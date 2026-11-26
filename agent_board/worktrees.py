"""git для задач: worktree на задачу, злиття в основну гілку, прибирання. Лише git з явним cwd, без оболонки."""
import os
import re
import shutil
import subprocess
from pathlib import Path

BRANCH_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,120}")


class GitError(Exception):
    pass


def _git(cwd: str, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    try:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                           env={**_base_env(), "LC_ALL": "C", "LANGUAGE": "C", "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GitError(f"git: {exc}") from None
    if check and r.returncode:
        raise GitError((r.stderr or r.stdout).strip() or "помилка git")
    return r


def _base_env() -> dict:
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _branch_ok(name: str) -> None:
    if not BRANCH_RE.fullmatch(name or "") or ".." in name or name == "HEAD":
        raise GitError(f"неприпустима назва гілки: {name!r}")


def is_repo(path: str) -> bool:
    return _git(path, "rev-parse", "--is-inside-work-tree", check=False).stdout.strip() == "true"


def current_branch(path: str) -> str:
    r = _git(path, "symbolic-ref", "--short", "-q", "HEAD", check=False)
    if r.returncode or not r.stdout.strip():
        raise GitError("основна тека не на гілці (detached HEAD) — перемкніть її на гілку")
    return r.stdout.strip()


def dirty(path: str, untracked: bool = False) -> bool:
    """Незакомічені зміни у відстежуваних файлах; з untracked=True ще й невідстежувані (не з .gitignore)."""
    return bool(_git(path, "status", "--porcelain", "-uall" if untracked else "--untracked-files=no").stdout.strip())


def branch_exists(root: str, branch: str) -> bool:
    return _git(root, "rev-parse", "-q", "--verify", f"refs/heads/{branch}", check=False).returncode == 0


def create(root: str, branch: str, path: str, base: str) -> None:
    """Нова гілка й worktree. Якщо git упав посередині (гілку вже створено, checkout чи хук — ні), прибираємо своє,
    щоб повтор не впав на «гілка вже є». Наявну гілку не чіпаємо."""
    _branch_ok(branch)
    _branch_ok(base)
    if branch_exists(root, branch):
        raise GitError(f"гілка {branch} уже є")
    existed = Path(path).exists()
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise GitError(f"теку для worktree не створити: {exc}") from None
    try:
        _git(root, "worktree", "add", "-b", branch, "--", path, base)
    except GitError:
        if not existed and Path(path).exists():
            _git(root, "worktree", "remove", "--force", "--", path, check=False)
            if Path(path).exists():
                shutil.rmtree(path, ignore_errors=True)
        _git(root, "worktree", "prune", check=False)
        if branch_exists(root, branch):
            _git(root, "branch", "-D", branch, check=False)
        raise


def _has_ref(root: str, ref: str) -> bool:
    return _git(root, "rev-parse", "-q", "--verify", ref, check=False).returncode == 0


def _busy(root: str) -> str | None:
    """Ваша незавершена операція в основній теці: злиття, cherry-pick, revert чи rebase."""
    for ref, what in (("MERGE_HEAD", "злиття"), ("CHERRY_PICK_HEAD", "cherry-pick"), ("REVERT_HEAD", "revert")):
        if _has_ref(root, ref):
            return what
    for name in ("rebase-merge", "rebase-apply"):
        if (Path(root) / _git(root, "rev-parse", "--git-path", name).stdout.strip()).exists():
            return "rebase"
    return None


def ahead(root: str, base: str, branch: str) -> int:
    """Скільки комітів гілки ще немає в base."""
    _branch_ok(base)
    _branch_ok(branch)
    return int(_git(root, "rev-list", "--count", f"{base}..{branch}", "--").stdout.strip() or 0)


def check_merge(root: str, branch: str, base: str) -> None:
    """GitError, якщо зливати зараз не можна; основну теку не змінює."""
    _branch_ok(branch)
    busy = _busy(root)
    if busy:
        raise GitError(f"в основній теці незавершене {busy} — завершіть або скасуйте його")
    if current_branch(root) != base:
        raise GitError(f"основна тека не на гілці {base} — перемкніть її або злийте вручну")
    if dirty(root):
        raise GitError("в основній теці є незакомічені зміни — закомітьте чи сховайте їх")


def merge(root: str, branch: str, base: str) -> str:
    """'merged' або 'conflict' (злиття скасовано, основна тека як була). GitError — якщо зливати не можна.
    Скасовуємо лише своє злиття: до нього MERGE_HEAD не було (check_merge)."""
    check_merge(root, branch, base)
    try:
        r = _git(root, "-c", "commit.gpgsign=false", "merge", "--no-ff", "--no-edit", branch, check=False)
    except GitError:
        try:
            if _has_ref(root, "MERGE_HEAD"):
                _git(root, "merge", "--abort", check=False)
        except GitError:
            pass
        raise
    if r.returncode == 0:
        return "merged"
    # конфлікт — лише коли є нерозв'язані файли; MERGE_HEAD без них лишає, наприклад, хук pre-merge-commit, що не пустив
    conflict = bool(_git(root, "ls-files", "-u", check=False).stdout.strip())
    if _has_ref(root, "MERGE_HEAD"):
        _git(root, "merge", "--abort", check=False)
    if conflict:
        return "conflict"
    raise GitError((r.stderr or r.stdout).strip() or "злиття не вдалося")


def remove(root: str, path: str, branch: str | None = None) -> None:
    if Path(path).exists():
        _git(root, "worktree", "remove", "--", path)
    _git(root, "worktree", "prune", check=False)
    if branch:
        _branch_ok(branch)
        _git(root, "branch", "-d", branch)
