import ipaddress
import logging
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

FALLBACK_WORKTREE_RULES = [r"/\.worktrees/(?P<project>[^/]+)/(?P<worktree>[^/]+)"]

# Ізольований виклик: без user settings (хуків), плагінів, MCP і скілів; транскрипт не зберігається.
SUMMARY_COMMAND = [
    "claude", "-p", "--model", "haiku", "--output-format", "json",
    "--no-session-persistence", "--tools", "",
    "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands",
]

SIMPLE_KEYS = (
    "board_name", "planet", "host", "port", "poll_seconds", "max_age_days", "summary_enabled", "summary_quiet_seconds",
    "summary_concurrency", "summary_per_hour", "summary_retry_seconds", "summary_backoff_max_seconds",
    "summary_breaker_failures", "summary_breaker_seconds", "summary_timeout_seconds",
    "summary_command", "summary_exclude_families", "worktree_rules",
    "auto_title", "max_terminals", "close_archived_after", "dictation_model", "dictation_threads", "dictation_languages",
    "allowed_hosts", "tailnet_only",
)
PATH_KEYS = ("claude_dir", "db_path", "haiku_cwd", "icon", "access_token_file")
DEFAULT_CLAUDE_DIR = Path.home() / ".claude"
TAILNET_NET = ipaddress.ip_network("100.64.0.0/10")  # адреси Tailscale (IPv4)
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{20,}")  # безпечно для cookie; згенерувати: python3 -c "import secrets; print(secrets.token_urlsafe(32))"
log = logging.getLogger("agent_board")


class ConfigError(ValueError):
    """Помилка в конфігу, яку показуємо користувачеві без трасування."""


@dataclass
class Family:
    name: str
    icon: str
    projects: list[str]


@dataclass
class Config:
    board_name: str = "Свої"
    icon: Path | None = None  # значок у заголовку й favicon; відносний шлях — від кореня репозиторію
    planet: str = "ringed"  # велика планета на фоні: "ringed" (блакитна з кільцем) або "mars"
    claude_dir: Path = field(default_factory=lambda: DEFAULT_CLAUDE_DIR)
    db_path: Path = field(default_factory=lambda: Path.home() / ".local/share/agent-board/board.db")
    haiku_cwd: Path = field(default_factory=lambda: Path.home() / ".local/share/agent-board/haiku")
    home: Path = field(default_factory=Path.home)
    host: str = "127.0.0.1"
    port: int = 8091
    poll_seconds: float = 5.0
    max_age_days: int = 14
    summary_enabled: bool = True
    summary_quiet_seconds: int = 30
    summary_concurrency: int = 2
    summary_per_hour: int = 20
    summary_retry_seconds: int = 600
    summary_backoff_max_seconds: int = 21600
    summary_breaker_failures: int = 5
    summary_breaker_seconds: int = 3600
    summary_timeout_seconds: int = 120
    auto_title: bool = True  # розмови дошки перейменовуються за темою картки (хук лише для них, ваш settings.json не змінюється)
    max_terminals: int = 12  # одночасно відкритих терміналів дошки (кожен Claude — сотні МБ пам'яті)
    close_archived_after: int = 300  # секунд: простій Claude на картці «Готово»/«Відкладено», після якого термінал закривається; 0 — ніколи
    dictation_model: str = "small"  # модель faster-whisper з локального кешу
    dictation_threads: int = 8
    dictation_languages: list[str] = field(default_factory=lambda: ["uk", "ru", "en"])  # між чим вибирає «авто»
    allowed_hosts: list[str] = field(default_factory=list)  # ще дозволені Host (з портом, якщо не 443), напр. адреса tailscale serve; лише у вашому tailnet
    tailnet_only: bool = False  # дошка лише для Tailscale: слухає 127.0.0.1 і адресу tailnet у host, lan заборонено, потрібен access_token_file
    access_token_file: Path | None = None  # токен доступу; без нього дошка відкривається без входу (лише коли не tailnet_only)
    access_token: str = ""  # прочитано з access_token_file; порожньо — перевірки немає
    summary_command: list[str] = field(default_factory=lambda: list(SUMMARY_COMMAND))
    summary_exclude_families: list[str] = field(default_factory=list)
    summary_exclude_paths: list[str] = field(default_factory=list)
    worktree_rules: list[str] = field(default_factory=lambda: list(FALLBACK_WORKTREE_RULES))
    project_paths: list[tuple[str, str]] = field(default_factory=list)
    families: list[Family] = field(default_factory=list)

    def config_dir_env(self) -> str:
        """Значення CLAUDE_CONFIG_DIR для команди resume; порожньо для типової ~/.claude."""
        return "" if self.claude_dir == DEFAULT_CLAUDE_DIR else str(self.claude_dir)


def _expand(path: str) -> str:
    return str(Path(path).expanduser()).rstrip("/")


def load_config(path: Path | None) -> Config:
    data = {}
    if path is not None and path.exists():
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    cfg = Config()
    board = data.get("board", {})
    for key in SIMPLE_KEYS:
        if key in board:
            setattr(cfg, key, board[key])
    for key in PATH_KEYS:
        if key in board:
            setattr(cfg, key, Path(board[key]).expanduser())
    cfg.summary_exclude_paths = [_expand(p) for p in board.get("summary_exclude_paths", [])]
    if os.environ.get("AGENT_BOARD_CLAUDE_DIR"):
        cfg.claude_dir = Path(os.environ["AGENT_BOARD_CLAUDE_DIR"])
    if os.environ.get("AGENT_BOARD_DB"):
        cfg.db_path = Path(os.environ["AGENT_BOARD_DB"])
    if os.environ.get("AGENT_BOARD_NO_SUMMARY") == "1":
        cfg.summary_enabled = False
    cfg.families = [
        Family(name=f["name"], icon=f.get("icon", "📁"), projects=list(f.get("projects", [])))
        for f in data.get("family", [])
    ]
    cfg.project_paths = [(_expand(p["path"]), p["name"]) for p in data.get("project", [])]
    if cfg.summary_enabled and cfg.claude_dir != DEFAULT_CLAUDE_DIR:
        # Безпечна відмова: дошка не свого акаунта ніколи не шле розмови в Haiku, навіть якщо рядок забули.
        log.warning("Haiku disabled: claude_dir %s is not %s", cfg.claude_dir, DEFAULT_CLAUDE_DIR)
        cfg.summary_enabled = False
    if cfg.access_token_file is not None:
        cfg.access_token = _read_token(cfg.access_token_file)
    if cfg.tailnet_only:
        _check_tailnet(cfg)
    return cfg


def _read_token(path: Path) -> str:
    try:
        token = path.read_text(encoding="utf-8").strip()
    except OSError as e:
        raise ConfigError(f"access_token_file: не читається {path} ({e.strerror})") from e
    if not TOKEN_RE.fullmatch(token):
        raise ConfigError(f"access_token_file {path}: токен має бути щонайменше 20 символів A-Z, a-z, 0-9, _ або -")
    return token


def _check_tailnet(cfg: Config) -> None:
    """Робоча дошка: лише ноутбук і його tailnet. lan (0.0.0.0, LAN-адреса) відхиляється на старті."""
    try:
        addr = ipaddress.ip_address(cfg.host)
    except ValueError:
        addr = None
    if addr is None or addr.version != 4 or addr not in TAILNET_NET:
        raise ConfigError(f"tailnet_only: host має бути адресою Tailscale з 100.64.0.0/10, а не «{cfg.host}»; "
                          "lan для цієї дошки заборонено")
    if not cfg.access_token:
        raise ConfigError("tailnet_only: потрібен access_token_file з окремим токеном цієї дошки")
    # Host, з яким телефон звертається по адресі tailnet, дозволений сам собою (без allowed_hosts).
    cfg.allowed_hosts = [*cfg.allowed_hosts, f"{cfg.host}:{cfg.port}"]
