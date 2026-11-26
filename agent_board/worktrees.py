"""git для задач: worktree на задачу, злиття в основну гілку, прибирання. Лише git з явним cwd, без оболонки."""
import os
import re
import subprocess
from pathlib import Path

BRANCH_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,120}")


class GitError(Exception):
    pass


def _git(cwd: str, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    try:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=60,
                           env={"GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C", **_base_env()})
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GitError(f"git: {exc}") from None
    if check and r.returncode:
        raise GitError((r.stderr or r.stdout).strip() or "помилка git")
    return r


def _base_env() -> dict:
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _branch_ok(name: str) -> None:
    if not BRANCH_RE.fullmatch(name or "") or ".." in name:
        raise GitError(f"неприпустима назва гілки: {name!r}")


def is_repo(path: str) -> bool:
    return _git(path, "rev-parse", "--is-inside-work-tree", check=False).stdout.strip() == "true"


def current_branch(path: str) -> str:
    return _git(path, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()


def dirty(path: str) -> bool:
    """Незакомічені зміни у відстежуваних файлах (невідстежувані не рахуються)."""
    return bool(_git(path, "status", "--porcelain", "--untracked-files=no").stdout.strip())


def create(root: str, branch: str, path: str, base: str) -> None:
    _branch_ok(branch)
    _branch_ok(base)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    _git(root, "worktree", "add", "-b", branch, "--", path, base)


def merge(root: str, branch: str, base: str) -> str:
    """'merged' або 'conflict' (злиття скасовано, основна тека як була). GitError — якщо зливати не можна."""
    _branch_ok(branch)
    if current_branch(root) != base:
        raise GitError(f"основна тека не на гілці {base} — перемкніть її або злийте вручну")
    if dirty(root):
        raise GitError("в основній теці є незакомічені зміни — закомітьте чи сховайте їх")
    r = _git(root, "merge", "--no-ff", "--no-edit", branch, check=False)
    if r.returncode == 0:
        return "merged"
    _git(root, "merge", "--abort", check=False)
    if "CONFLICT" in r.stdout + r.stderr:
        return "conflict"
    raise GitError((r.stderr or r.stdout).strip() or "злиття не вдалося")


def remove(root: str, path: str, branch: str | None = None) -> None:
    if Path(path).exists():
        _git(root, "worktree", "remove", "--", path)
    _git(root, "worktree", "prune", check=False)
    if branch:
        _branch_ok(branch)
        _git(root, "branch", "-d", branch)
