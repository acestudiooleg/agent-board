import http.client
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

from agent_board.board import Board
from agent_board.config import Config
from agent_board.server import MAX_SSE, build, make_handler
from agent_board.store import Store
from tests.helpers import assistant, human, write_lines


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        write_lines(root / "claude" / "projects" / "-p" / "aaa.jsonl",
                    [human("привіт", cwd="/home/u/server/x"), assistant("вітаю")])
        cfg = Config(claude_dir=root / "claude", db_path=root / "b.db", home=root, summary_enabled=False)
        self.board = Board(cfg, Store(cfg.db_path))
        self.board.scan()
        self.launched = []
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(
            self.board, cfg, launcher=lambda argv, **kw: self.launched.append(argv), terminator_config=root / "term.config"))
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.port = self.httpd.server_address[1]

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.board.close()
        self.tmp.cleanup()

    def req(self, method, path, body=None, headers=None, raw=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{self.port}"} if method == "POST" else {}
        h.update(headers or {})
        data = raw if raw is not None else (json.dumps(body) if body is not None else None)
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse()
        payload = r.read()
        conn.close()
        return r.status, r.getheader("Content-Type"), payload

    def test_upload_saves_file_and_returns_path(self):
        octet = {"Content-Type": "application/octet-stream"}
        status, _, body = self.req("POST", "/api/upload?name=" + quote("../../Скрін 1.PNG"), headers=octet, raw=b"\x89PNG data")
        self.assertEqual(status, 200, body)
        path = Path(json.loads(body)["path"])
        self.assertEqual(path.parent, Path(self.tmp.name) / "uploads" / "b")
        self.assertTrue(path.name.endswith("-Скрін-1.png"), path.name)
        self.assertEqual(path.read_bytes(), b"\x89PNG data")
        self.assertEqual(self.req("POST", "/api/upload?name=x", headers=octet, raw=b"")[0], 413)
        self.assertEqual(self.req("POST", "/api/upload?name=x", raw=b"x")[0], 403)  # лише octet-stream
        self.assertEqual(self.req("POST", "/api/upload?name=x", headers={**octet, "Origin": "http://evil"}, raw=b"x")[0], 403)

    def test_index_and_board(self):
        status, ctype, _ = self.req("GET", "/")
        self.assertEqual((status, "text/html" in ctype), (200, True))
        status, _, body = self.req("GET", "/api/board?t=1")
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual([c["id"] for c in data["cards"]], ["aaa"])
        self.assertFalse(data["haiku"]["enabled"])
        self.assertEqual(data["board"], "Свої")
        self.assertEqual(data["planet"], "ringed")
        self.assertRegex(data["build"], r"^[0-9a-f]{12}$")

    def test_mobile_files_are_served_and_linked(self):
        status, ctype, body = self.req("GET", "/mobile.js")
        self.assertEqual((status, ctype.split(";")[0]), (200, "text/javascript"))
        self.assertIn(b"window.Mobile", body)
        status, ctype, body = self.req("GET", "/mobile.css")
        self.assertEqual((status, ctype.split(";")[0]), (200, "text/css"))
        self.assertIn(b"@media", body)
        html = self.req("GET", "/")[2].decode()
        # після themes.css: правила телефона перекривають і класичні теми
        self.assertLess(html.index('href="/themes.css"'), html.index('href="/mobile.css"'))
        self.assertLess(html.index('src="/terminal.js"'), html.index('src="/mobile.js"'))

    def test_import_from_hub_is_served_and_linked(self):
        status, ctype, body = self.req("GET", "/import.js")
        self.assertEqual((status, ctype.split(";")[0]), (200, "text/javascript"))
        self.assertIn(b"import", body)
        html = self.req("GET", "/")[2].decode()
        self.assertLess(html.index('src="/tasks.js"'), html.index('src="/import.js"'))

    def test_cats_are_served_and_linked(self):
        status, ctype, body = self.req("GET", "/cats.js")
        self.assertEqual((status, ctype.split(";")[0]), (200, "text/javascript"))
        self.assertIn(b"window.Cats", body)
        status, ctype, body = self.req("GET", "/cats.css")
        self.assertEqual((status, ctype.split(";")[0]), (200, "text/css"))
        html = self.req("GET", "/")[2].decode()
        self.assertIn('id="cats"', html)
        self.assertIn('href="/cats.css"', html)
        self.assertLess(html.index('src="/cats.js"'), html.index('src="/mobile.js"'))

    def test_mark_and_validation(self):
        self.assertEqual(self.req("POST", "/api/mark", {"id": "aaa", "kind": "done"})[0], 200)
        self.assertEqual(self.board.card("aaa")["state"], "done")
        self.assertEqual(self.req("POST", "/api/mark", {"id": "aaa", "kind": "nope"})[0], 400)
        self.assertEqual(self.req("POST", "/api/mark", {"id": "aaa", "kind": "snooze", "days": "x"})[0], 400)
        self.assertEqual(self.req("POST", "/api/mark", {"id": "zzz", "kind": "done"})[0], 404)

    def test_jump(self):
        status, _, body = self.req("POST", "/api/jump", {"id": "aaa"})
        self.assertEqual(status, 200)
        self.assertIn("claude --resume aaa", json.loads(body)["command"])
        self.assertEqual(self.launched[0][:2], ["terminator", "-u"])  # справжній Terminator у тестах не запускається
        self.assertEqual(self.req("POST", "/api/jump", {"id": "zzz"})[0], 404)

    def test_open_link_in_default_browser(self):
        self.assertEqual(self.req("POST", "/api/open", {"url": "https://example.com/a?b=1"})[0], 200)
        self.assertEqual(self.launched, [["xdg-open", "https://example.com/a?b=1"]])
        for bad in ("file:///etc/passwd", "javascript:alert(1)", "--help", "https://", "http://[", "https://a b", 5, None, "https://e.com/" + "x" * 5000):
            self.assertEqual(self.req("POST", "/api/open", {"url": bad})[0], 400, bad)
        self.assertEqual(len(self.launched), 1)

    def test_sse_sends_board_event(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", "/api/events")
        r = conn.getresponse()
        self.assertIn("text/event-stream", r.getheader("Content-Type"))
        self.assertEqual(r.fp.readline().decode().strip(), "event: board")
        data = json.loads(r.fp.readline().decode()[len("data: "):])
        self.assertEqual(data["cards"][0]["id"], "aaa")
        conn.close()

    def test_foreign_host_is_rejected(self):
        self.assertEqual(self.req("GET", "/api/board", headers={"Host": "evil.example:8091"})[0], 403)

    def test_post_guards(self):
        body = json.dumps({"id": "aaa", "kind": "done"})
        self.assertEqual(self.req("POST", "/api/mark", raw=body, headers={"Content-Type": "text/plain"})[0], 403)
        self.assertEqual(self.req("POST", "/api/mark", raw=body, headers={"Origin": "http://evil.example"})[0], 403)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)  # POST без Origin
        conn.request("POST", "/api/mark", body=body, headers={"Content-Type": "application/json"})
        self.assertEqual(conn.getresponse().status, 403)
        conn.close()
        self.assertNotEqual(self.board.card("aaa")["state"], "done")

    def test_bad_content_length(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.putrequest("POST", "/api/mark")
        for k, v in (("Content-Type", "application/json"), ("Origin", f"http://127.0.0.1:{self.port}"), ("Content-Length", "abc")):
            conn.putheader(k, v)
        conn.endheaders()
        self.assertEqual(conn.getresponse().status, 400)
        conn.close()

    def test_sse_connection_cap(self):
        conns = []
        try:
            for _ in range(MAX_SSE):
                conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
                conn.request("GET", "/api/events")
                r = conn.getresponse()
                self.assertEqual(r.status, 200)
                r.fp.readline()  # дочекатися, поки потік зайняв слот
                conns.append(conn)
            extra = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            extra.request("GET", "/api/events")
            self.assertEqual(extra.getresponse().status, 503)  # лише статус: тіло потоку не читаємо
            conns.append(extra)
        finally:
            for conn in conns:
                conn.close()

    def test_build_scans_before_serving(self):
        cfg = Config(claude_dir=self.board.cfg.claude_dir, db_path=self.board.cfg.db_path.with_name("b2.db"),
                     home=self.board.cfg.home, summary_enabled=False, port=0)
        board, httpd = build(cfg)
        try:
            version, cards = board.snapshot()
            self.assertGreaterEqual(version, 1)
            self.assertEqual([c["id"] for c in cards], ["aaa"])
        finally:
            httpd.server_close()
            board.close()

    def test_icon(self):
        self.assertEqual(self.req("GET", "/icon")[0], 404)  # значок не задано
        self.board.cfg.icon = Path("assets/a-mark.svg")  # відносно кореня репозиторію
        status, ctype, body = self.req("GET", "/icon")
        self.assertEqual((status, ctype), (200, "image/svg+xml"))
        self.assertIn(b"<svg", body)
        self.board.cfg.icon = Path(self.tmp.name) / "x.txt"
        self.assertEqual(self.req("GET", "/icon")[0], 404)

    def test_resume_in_card(self):
        resume = self.board.card("aaa")["resume"]
        self.assertTrue(resume.startswith("cd /home/u/server/x && CLAUDE_CONFIG_DIR="))  # тестова тека — не ~/.claude
        self.assertTrue(resume.endswith("claude --resume aaa"))

    def test_projects_api(self):
        status, _, body = self.req("GET", "/api/projects")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["user"], [])
        status, _, body = self.req("POST", "/api/projects", {"action": "save", "path": "/home/u/server/x", "name": "Ікс"})
        data = json.loads(body)
        self.assertEqual((status, data["user"][0]["name"], data["user"][0]["count"]), (200, "Ікс", 1))
        self.assertEqual(self.board.card("aaa")["project"], "Ікс")  # розмова з цієї теки підтягнулась
        self.assertEqual(self.req("POST", "/api/projects", {"action": "save", "path": "relative", "name": "x"})[0], 400)
        self.assertEqual(self.req("POST", "/api/projects", {"action": "save", "path": "/a", "name": ""})[0], 400)
        status, _, body = self.req("POST", "/api/projects", {"action": "delete", "path": "/home/u/server/x"})
        self.assertEqual(json.loads(body)["user"], [])
        self.assertEqual(self.board.card("aaa")["project"], "x")

    def test_project_icon_api(self):
        status, _, body = self.req("POST", "/api/projects", {"action": "icon", "name": "x", "icon": "🚀"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["detected"][0]["icon"], "🚀")
        self.assertEqual(self.board.card("aaa")["project_icon"], "🚀")
        self.assertEqual(self.req("POST", "/api/projects", {"action": "icon", "name": "x", "icon": "x" * 9})[0], 400)
        self.req("POST", "/api/projects", {"action": "icon", "name": "x", "icon": ""})
        self.assertIsNone(self.board.card("aaa")["project_icon"])

    def test_unknown_path(self):
        self.assertEqual(self.req("GET", "/nope")[0], 404)


TOKEN = "Zq3-robochyi_token_0123456789"
OTHER = "Acestudio-personal-token-9876543210"


class TokenAccessTest(unittest.TestCase):
    """Робоча дошка з access_token: без токена — 401, з чужим токеном — 401, з власним — працює."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        write_lines(root / "claude" / "projects" / "-p" / "aaa.jsonl", [human("привіт", cwd="/x"), assistant("вітаю")])
        probe = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        self.port = probe.server_address[1]
        probe.server_close()
        self.cfg = Config(claude_dir=root / "claude", db_path=root / "b.db", home=root, summary_enabled=False, port=self.port,
                          access_token=TOKEN, allowed_hosts=[f"127.0.0.1:{self.port}"])
        self.board = Board(self.cfg, Store(self.cfg.db_path))
        self.board.scan()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), make_handler(self.board, self.cfg, launcher=lambda *a, **k: None,
                                                                                 terminator_config=root / "term.config"))
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.board.close()
        self.tmp.cleanup()

    def req(self, method, path, cookie=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{self.port}"} if method == "POST" else {}
        if cookie:
            h["Cookie"] = cookie
        conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
        r = conn.getresponse()
        payload = r.read()
        headers = r.getheaders()
        conn.close()
        return r.status, dict(headers), payload

    def test_without_token_everything_is_401(self):
        self.assertEqual(self.req("GET", "/")[0], 401)
        self.assertEqual(self.req("GET", "/api/board")[0], 401)
        self.assertEqual(self.req("GET", "/api/events")[0], 401)
        self.assertEqual(self.req("POST", "/api/projects", body={"action": "save"})[0], 401)

    def test_other_board_token_is_401_and_sets_no_cookie(self):
        status, headers, _ = self.req("GET", f"/?token={OTHER}")
        self.assertEqual(status, 401)
        self.assertNotIn("Set-Cookie", headers)
        self.assertEqual(self.req("GET", "/api/board", cookie=f"agent_board_{self.port}={OTHER}")[0], 401)

    def test_own_token_sets_cookie_and_redirects_without_token_in_url(self):
        status, headers, _ = self.req("GET", f"/?token={TOKEN}")
        self.assertEqual(status, 302)
        self.assertEqual(headers["Location"], "/")
        cookie = headers["Set-Cookie"]
        self.assertIn(f"agent_board_{self.port}={TOKEN}", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        jar = f"agent_board_{self.port}={TOKEN}"
        self.assertEqual(self.req("GET", "/", cookie=jar)[0], 200)
        self.assertEqual(json.loads(self.req("GET", "/api/board", cookie=jar)[2])["board"], "Свої")

    def test_token_only_on_root_page_not_on_other_paths(self):
        self.assertEqual(self.req("GET", f"/api/board?token={TOKEN}")[0], 401)

    def test_post_needs_cookie_and_host_check_still_applies(self):
        jar = f"agent_board_{self.port}={TOKEN}"
        self.assertEqual(self.req("POST", "/api/projects", cookie=jar, body={"action": "save"})[0], 400)  # пройшло токен і пішло далі
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", "/api/board", headers={"Host": "evil.example", "Cookie": jar})
        self.assertEqual(conn.getresponse().status, 403)
        conn.close()

    def test_tailnet_build_also_listens_on_loopback(self):
        cfg = Config(claude_dir=self.cfg.claude_dir, db_path=self.cfg.db_path.with_name("b3.db"), home=self.cfg.home,
                     summary_enabled=False, port=0, host="127.0.0.1", tailnet_only=True, access_token=TOKEN)
        board, httpd = build(cfg)
        try:
            self.assertEqual([s.server_address[0] for s in httpd.extra_servers], ["127.0.0.1"])
        finally:
            httpd.server_close()
            for extra in httpd.extra_servers:
                extra.server_close()
            board.close()


if __name__ == "__main__":
    unittest.main()
