"""Файли, прикладені з дошки (скриншоти з телефона тощо): лежать на сервері, Claude читає їх за шляхом."""
import re
import secrets
import time
from pathlib import Path

MAX_UPLOAD = 25 * 1024 * 1024
KEEP_DAYS = 30


def safe_name(name: str) -> str:
    """Ім'я без шляху й небезпечних символів; розширення лишається, щоб Claude знав тип."""
    name = Path(name.replace("\\", "/")).name
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    stem = re.sub(r"[^\w.-]+", "-", stem, flags=re.UNICODE).strip("-.")[:60] or "file"
    ext = re.sub(r"[^A-Za-z0-9]", "", ext)[:10].lower()
    return f"{stem}.{ext}" if ext else stem


def save(folder: Path, name: str, data: bytes) -> Path:
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    prune(folder)
    path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}-{safe_name(name)}"
    with open(path, "xb") as f:
        f.write(data)
    path.chmod(0o600)
    return path


def prune(folder: Path, days: int = KEEP_DAYS) -> None:
    old = time.time() - days * 86400
    for p in folder.iterdir():
        try:
            if p.is_file() and p.stat().st_mtime < old:
                p.unlink()
        except OSError:
            pass
