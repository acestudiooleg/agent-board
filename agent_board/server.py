import hashlib
import hmac
import json
import logging
import os
import subprocess
import sys
import threading
import time
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import editor, system, trust, uploads
from .board import Board
from .config import Config, ConfigError, load_config
from .dictation import MAX_PCM, Dictation
from .jump import TERMINATOR_CONFIG, clean_env, open_in_terminator
from .store import Store
from .runner import Runner
from .term_api import TermService
from .tasks import TaskError
from .terminal import Terminals, board_settings

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web" / "index.html"
ICON_TYPES = {".svg": "image/svg+xml", ".png": "image/png"}
log = logging.getLogger("agent_board")
STATIC = {f"/{n}": t for n, t in (
    ("terminal.js", "text/javascript"), ("tasks.js", "text/javascript"), ("import.js", "text/javascript"), ("mobile.js", "text/javascript"), ("mobile.css", "text/css"), ("themes.js", "text/javascript"), ("themes.css", "text/css"), ("cats.js", "text/javascript"), ("cats.css", "text/css"), ("vendor/xterm.js", "text/javascript"), ("vendor/addon-fit.js", "text/javascript"),
    ("vendor/addon-web-links.js", "text/javascript"), ("vendor/xterm.css", "text/css"))}
# Версія сторінки: відкриті вікна застосунку бачать, що після перезапуску дошки вона інша, і оновлюються самі.
BUILD = hashlib.sha256(b"".join(p.read_bytes() for p in [WEB, *(WEB.parent / n[1:] for n in STATIC)])).hexdigest()[:12]
MAX_BODY = 256 * 1024
MAX_SSE = 8
PING_SECONDS = 5  # закрита вкладка звільняє SSE-слот не пізніше ніж за стільки секунд


def board_payload(board: Board) -> dict:
    version, cards = board.snapshot()
    return {"version": version, "build": BUILD, "jump": system.can_open_window(), "editor": bool(editor.command()), "dictation": bool(board.term and board.term.dictation.available),
            "terminals": {"open": board.term.open_count, "max": board.term.terminals.max_terminals} if board.term else None, "board": board.cfg.board_name, "planet": board.cfg.planet, "cards": cards,
            "tasks": board.tasks.list(board.cfg.max_age_days), "composers": board.tasks.composers(), "task_projects": board.task_projects(),
            "haiku": board.summary_status()}


def is_web_url(url) -> bool:
    """Лише http(s) із хостом, без пробілів і керівних символів: іде аргументом у xdg-open / open."""
    if not isinstance(url, str) or len(url) > 4096 or any(ch.isspace() or not ch.isprintable() for ch in url):
        return False
    try:
        parts = urlsplit(url)
        return parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False


def manifest(cfg: Config) -> dict:
    """Для «Встановити застосунок» у Chrome та Edge: власне вікно й значок без Electron."""
    out = {"name": cfg.board_name, "short_name": cfg.board_name, "id": "/", "start_url": "/", "display": "standalone",
           "background_color": "#050c1c", "theme_color": "#050c1c"}
    ctype = ICON_TYPES.get(cfg.icon.suffix.lower()) if cfg.icon else None
    if ctype:
        out["icons"] = [{"src": "/icon", "type": ctype, "sizes": "any" if ctype.endswith("svg+xml") else "512x512"}]
    return out


def upload_dir(cfg: Config) -> Path:
    return cfg.db_path.parent / "uploads" / cfg.db_path.stem


def make_handler(board: Board, cfg: Config, launcher=subprocess.Popen, terminator_config: Path = TERMINATOR_CONFIG,
                 term: TermService | None = None):
    sse_slots = threading.BoundedSemaphore(MAX_SSE)
    cookie_name = f"agent_board_{cfg.port}"  # cookie не розрізняє порти: токен кожної дошки має окреме ім'я

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _hosts(self) -> set[str]:
            port = self.server.server_address[1]
            return {f"127.0.0.1:{port}", f"localhost:{port}", *cfg.allowed_hosts}

        def _admit(self, post: bool) -> bool:
            """Токен дошки (tailnet_only): cookie, або ?token= на «/» — тоді ставимо cookie і переадресовуємо без токена в адресі."""
            token = cfg.access_token.encode()
            cookie = SimpleCookie()
            try:
                cookie.load(self.headers.get("Cookie") or "")
            except CookieError:
                pass
            if (morsel := cookie.get(cookie_name)) and hmac.compare_digest(morsel.value.encode(), token):
                return True
            url = urlsplit(self.path)
            given = (parse_qs(url.query).get("token") or [""])[0].encode()
            if not post and url.path == "/" and hmac.compare_digest(given, token):
                self.send_response(302)
                self.send_header("Location", "/")
                self.send_header("Set-Cookie", f"{cookie_name}={cfg.access_token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return False
            self._send(401, "401: потрібен токен доступу до цієї дошки".encode(), "text/plain; charset=utf-8")
            return False

        def _guard(self, post: bool, want: str = "application/json") -> bool:
            """Захист від DNS rebinding і CSRF: лише наш Host, а POST — лише JSON з нашого Origin."""
            if self.headers.get("Host") not in self._hosts():
                self._json(403, {"error": "forbidden host"})
                return False
            if cfg.access_token and not self._admit(post):
                return False
            if post:
                ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                origin = self.headers.get("Origin")
                if ctype != want or origin is None or origin.split("://", 1)[-1] not in self._hosts():
                    self._json(403, {"error": "forbidden origin"})
                    return False
            return True

        def _body(self) -> dict | None:
            """None — тіло не прочитати (невалідний Content-Length чи JSON)."""
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if not 0 <= length <= MAX_BODY:
                    return None
                data = json.loads(self.rfile.read(length) or b"{}")
            except (ValueError, json.JSONDecodeError):
                return None
            return data if isinstance(data, dict) else None

        def do_GET(self):
            if not self._guard(post=False):
                return
            path = urlsplit(self.path).path
            if path == "/":
                self._send(200, WEB.read_bytes(), "text/html; charset=utf-8")
            elif path == "/manifest.webmanifest":
                self._send(200, json.dumps(manifest(cfg), ensure_ascii=False).encode(), "application/manifest+json; charset=utf-8")
            elif path in STATIC:
                self._send(200, (WEB.parent / path[1:]).read_bytes(), STATIC[path] + "; charset=utf-8")
            elif path == "/api/term/stream":
                self._term_stream()
            elif path == "/icon":
                self._icon()
            elif path == "/api/board":
                self._json(200, board_payload(board))
            elif path == "/api/projects":
                self._json(200, board.projects_overview())
            elif path == "/api/folders":
                self._json(200, {"folders": board.folders()})
            elif path == "/api/events":
                self._events()
            else:
                self._json(404, {"error": "not found"})

        def _icon(self):
            icon = cfg.icon
            if icon is not None and not icon.is_absolute():
                icon = ROOT / icon
            ctype = ICON_TYPES.get(icon.suffix.lower()) if icon else None
            if not ctype or not icon.is_file():
                return self._json(404, {"error": "no icon"})
            self._send(200, icon.read_bytes(), ctype)

        def _term_stream(self):
            origin = self.headers.get("Origin")
            if origin is not None and origin.split("://", 1)[-1] not in self._hosts():
                return self._json(403, {"error": "forbidden origin"})
            key = (parse_qs(urlsplit(self.path).query).get("key") or [""])[0]
            viewer = term.viewers.claim(key) if term else None
            if viewer is None:
                return self._json(404, {"error": "unknown key"})

            def write(data: bytes) -> None:
                self.wfile.write(data)
                self.wfile.flush()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
            except OSError:
                return term.viewers.close(viewer)
            term.stream(viewer, write)

        def _dictate(self):
            if not self._guard(post=True, want="application/octet-stream"):
                return
            length = self.headers.get("Content-Length") or ""
            if not term or not length.isdigit() or not 0 < int(length) <= MAX_PCM:
                return self._json(413, {"error": "порожній або завеликий запис"})
            pcm = self.rfile.read(int(length))
            lang = (parse_qs(urlsplit(self.path).query).get("lang") or ["auto"])[0]
            self._json(*term.dictate(pcm, lang))

        def _upload(self):
            """Файл з телефона чи комп'ютера: зберігаємо на сервері, повертаємо шлях для повідомлення Claude."""
            if not self._guard(post=True, want="application/octet-stream"):
                return
            length = self.headers.get("Content-Length") or ""
            if not length.isdigit() or not 0 < int(length) <= uploads.MAX_UPLOAD:
                return self._json(413, {"error": f"порожній файл або більший за {uploads.MAX_UPLOAD // 2**20} МБ"})
            data = self.rfile.read(int(length))
            name = (parse_qs(urlsplit(self.path).query).get("name") or ["file"])[0]
            try:
                path = uploads.save(upload_dir(cfg), name, data)
            except OSError as exc:
                return self._json(500, {"error": f"не вдалося зберегти: {exc}"})
            self._json(200, {"path": str(path)})

        def _events(self):
            if not sse_slots.acquire(blocking=False):
                return self._json(503, {"error": "too many event streams"})
            try:
                self._stream()
            finally:
                sse_slots.release()

        def _stream(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            version = -1
            try:
                while True:
                    new = board.wait(version, PING_SECONDS)
                    if new == version:
                        self.wfile.write(b": ping\n\n")
                    else:
                        payload = board_payload(board)
                        version = payload["version"]
                        data = json.dumps(payload, ensure_ascii=False)
                        self.wfile.write(f"event: board\ndata: {data}\n\n".encode())
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                return

        def do_POST(self):
            if urlsplit(self.path).path == "/api/dictate":
                return self._dictate()
            if urlsplit(self.path).path == "/api/upload":
                return self._upload()
            if not self._guard(post=True):
                return
            path = urlsplit(self.path).path
            body = self._body()
            if body is None:
                return self._json(400, {"error": "bad body"})
            sid = body.get("id")
            if path == "/api/mark":
                kind = body.get("kind")
                if not isinstance(sid, str) or kind not in ("done", "snooze", "clear"):
                    return self._json(400, {"error": "bad request"})
                try:
                    days = float(body.get("days") or 1)
                    until = float(body["until"]) if body.get("until") else None
                except (TypeError, ValueError):
                    return self._json(400, {"error": "bad days/until"})
                if not board.mark(sid, kind, days, until):
                    return self._json(404, {"error": "unknown session"})
                return self._json(200, {"ok": True})
            if path == "/api/jump":
                card = board.card(sid) if isinstance(sid, str) else None
                if not card:
                    return self._json(404, {"error": "unknown session"})
                return self._json(200, open_in_terminator(card, cfg.config_dir_env(), popen=launcher,
                                                                 config_path=terminator_config,
                                                                 attach=term.jump_info(sid) if term else None))
            if path.startswith("/api/term/") and term:
                return self._json(*term.post(path, body))
            if path == "/api/title":
                return self._json(200, {"title": board.take_title(sid) if isinstance(sid, str) else None})
            if path.startswith("/api/tasks/") and board.runner:
                return self._json(*board.runner.post(path.removeprefix("/api/tasks/"), body, board))
            if path == "/api/tasks":
                return self._tasks(body)
            if path == "/api/open":
                return self._open(body.get("url"))
            if path == "/api/editor":
                return self._editor(body)
            if path == "/api/projects":
                return self._projects(body)
            return self._json(404, {"error": "not found"})

        def _open(self, url):
            """Посилання з панелі — у вашому звичайному браузері: вікно дошки має окремий профіль Chrome без логінів."""
            if not is_web_url(url):
                return self._json(400, {"error": "bad url"})
            self._launch(system.open_url_argv(url))

        def _tasks(self, body: dict):
            """Ваші зміни задач: add / edit / move / delete / confirm."""
            action, tid = body.get("action"), body.get("id")
            try:
                if action == "add":
                    folder = board.project_root(body.get("project"))
                    if not folder:
                        return self._json(400, {"error": "невідомий проєкт або тека — додайте її в «Проєкти»"})
                    task = board.tasks.add(folder["path"], folder["project"], body.get("title"), body.get("body") or "")
                elif type(tid) is not int:
                    return self._json(400, {"error": "bad request"})
                elif action == "edit":
                    cur = board.tasks.get(tid)
                    if cur and cur["state"] not in ("draft", "todo"):
                        return self._json(400, {"error": "задачу в роботі вже не змінити"})
                    fields = {k: body[k] for k in ("title", "body") if k in body}
                    task = board.tasks.update(tid, **fields)
                elif action == "confirm":
                    task = board.tasks.get(tid)
                    if not task or task["state"] != "draft":
                        return self._json(400, {"error": "це не чернетка"})
                    task = board.tasks.update(tid, state="todo")
                elif action == "move":
                    folder = board.project_root(body.get("project"))
                    if not folder:
                        return self._json(400, {"error": "невідомий проєкт або тека — додайте її в «Проєкти»"})
                    task = board.tasks.move(tid, folder["path"], folder["project"])
                elif action == "delete":
                    board.tasks.delete(tid)
                    task = None
                else:
                    return self._json(400, {"error": "bad request"})
            except TaskError as exc:
                return self._json(400, {"error": str(exc)})
            board.bump()
            return self._json(200, task or {"ok": True})

        def _editor(self, body: dict):
            """{id} — тека картки, {path} — одна з тек, які дошка вже знає: довільний шлях зі сторінки не відкриваємо."""
            card = board.card(body["id"]) if isinstance(body.get("id"), str) else None
            if card:
                folder = editor.folder(card)
            else:
                path = body.get("path") if isinstance(body.get("path"), str) else None
                folder = path and (next((f["path"] for f in board.folders() if f["path"] == path), None) or next(
                    (t["worktree"] for t in board.tasks.list() if t["worktree"] == path and t["state"] in ("running", "review", "conflict")
                     and Path(path).is_dir()), None))
            if not folder:
                return self._json(404, {"error": "теки цього проєкту немає"})
            command = editor.command()
            if not command:
                return self._json(501, {"error": "VS Code не знайдено"})
            self._launch([command, folder], path=folder)

        def _launch(self, argv: list[str], **extra):
            try:
                launcher(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, env=clean_env())
            except OSError as exc:
                return self._json(500, {"error": str(exc)})
            return self._json(200, {"ok": True, **extra})

        def _projects(self, body: dict):
            """{action: save, path, name, old_path?} | {action: delete, path} | {action: icon, name, icon}.
            Тека — абсолютна або з ~."""
            if body.get("action") == "icon":
                name, icon = body.get("name"), body.get("icon", "")
                if not isinstance(name, str) or not name.strip() or not isinstance(icon, str) or len(icon.strip()) > 8:
                    return self._json(400, {"error": "потрібні назва проєкту й значок (до 8 символів)"})
                board.set_project_icon(name.strip(), icon.strip())
                return self._json(200, board.projects_overview())
            def norm(value):
                if not isinstance(value, str) or not value.strip():
                    return None
                p = os.path.normpath(os.path.expanduser(value.strip()))
                return p if p.startswith("/") else None
            action, folder = body.get("action"), norm(body.get("path"))
            if not folder:
                return self._json(400, {"error": "тека має бути абсолютним шляхом або починатися з ~"})
            if action == "delete":
                board.delete_project(folder)
                return self._json(200, board.projects_overview())
            name = (body.get("name") or "").strip() if isinstance(body.get("name"), str) else ""
            if action != "save" or not name or len(name) > 80:
                return self._json(400, {"error": "потрібні назва (до 80 символів) і тека"})
            board.save_project(folder, name, norm(body.get("old_path")))
            return self._json(200, board.projects_overview())

    return Handler


def scan_loop(board: Board, interval: float, term: TermService | None = None) -> None:
    while True:
        try:
            board.scan()
            if term:
                term.tick()
        except Exception:
            log.exception("scan failed")
        time.sleep(interval)


def build(cfg: Config) -> tuple[Board, ThreadingHTTPServer]:
    """Дошка з уже виконаним першим сканом і сервер, який ще не слухає запити."""
    board = Board(cfg, Store(cfg.db_path))
    term = TermService(board, Terminals(f"agent-board-{cfg.port}", cfg.config_dir_env(),
                                        settings=board_settings(cfg.port, title=cfg.auto_title, uploads=upload_dir(cfg)), max_terminals=cfg.max_terminals,
                                        env={"AGENT_BOARD_PORT": str(cfg.port)}, path_prefix=str(ROOT)),
                       Dictation(cfg.dictation_model, cfg.dictation_threads, cfg.dictation_languages), close_after=cfg.close_archived_after)
    board.term = term
    board.runner = Runner(board.tasks, term.terminals, cfg.db_path.parent / "worktrees" / cfg.db_path.stem,
                          stop=term.stop_session, say=term.say, project_for=board.project_at,
                          outside=term.outside, trust=lambda path: trust.mark(trust.config_file(cfg.claude_dir), path),
                          untrust=lambda path: trust.forget(trust.config_file(cfg.claude_dir), path))
    check = threading.Thread(target=term.dictation.check, daemon=True)
    check.start()  # паралельно зі сканом
    board.scan()  # перший скан до старту HTTP, щоб сторінка одразу показала картки
    check.join()
    log.info("dictation: %s", "on" if term.dictation.available else "off (немає faster-whisper або моделі)")
    handler = make_handler(board, cfg, term=term)
    httpd = ThreadingHTTPServer((cfg.host, cfg.port), handler)
    httpd.daemon_threads = True
    httpd.extra_servers = []  # tailnet_only: ще 127.0.0.1 для браузера на ноутбуці; запускає main
    if cfg.tailnet_only:
        loopback = ThreadingHTTPServer(("127.0.0.1", cfg.port), handler)
        loopback.daemon_threads = True
        httpd.extra_servers.append(loopback)
    return board, httpd


def pid_file(cfg_path: Path) -> Path:
    return Path.home() / ".local/share/agent-board" / f"{cfg_path.stem}.pid"


def write_pid(cfg_path: Path) -> None:
    """Для `agent-board stop`: PID разом із часом старту, щоб не зупинити чужий процес."""
    path = pid_file(cfg_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"pid": os.getpid(), "start": system.proc_start(os.getpid())}))


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    system.prepare_environ()
    cfg_path = Path(argv[0]) if argv else Path(os.environ.get("AGENT_BOARD_CONFIG") or ROOT / "config.toml")
    try:
        cfg = load_config(cfg_path)
    except ConfigError as e:
        sys.exit(f"agent-board: {e}")
    board, httpd = build(cfg)
    threading.Thread(target=scan_loop, args=(board, cfg.poll_seconds, board.term), daemon=True).start()
    log.info("agent-board «%s» on http://%s:%s (claude_dir=%s, haiku=%s, tailnet_only=%s, token=%s)", cfg.board_name, cfg.host, cfg.port,
             cfg.claude_dir, "on" if cfg.summary_enabled else "off", cfg.tailnet_only, "on" if cfg.access_token else "off")
    for extra in httpd.extra_servers:
        threading.Thread(target=extra.serve_forever, daemon=True).start()
    write_pid(cfg_path)
    httpd.serve_forever()
