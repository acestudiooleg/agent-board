"""agent-board task review <n> "текст" | note <n> "текст" | add "назва" "опис" | add --draft "назва" ["опис"]
Для агентів у терміналах дошки: пише на дошку, чий порт у AGENT_BOARD_PORT; review/note — лише про задачу
цієї розмови (AGENT_BOARD_SESSION).
review/note — за номером задачі (тека неважлива, зокрема worktree); add — лише з розмови «＋ Нова задача»;
add --draft — у корені проєкту."""
import http.client
import json
import os
import sys


def main(argv: list[str]) -> int:
    port = os.environ.get("AGENT_BOARD_PORT", "")
    if not port.isdigit():
        print("AGENT_BOARD_PORT не задано: команда працює лише в терміналі, який запустила дошка", file=sys.stderr)
        return 1
    if len(argv) >= 3 and argv[0] in ("review", "note") and argv[1].isdigit() and " ".join(argv[2:]).strip():
        body = {"action": argv[0], "id": int(argv[1]), "text": " ".join(argv[2:]).strip(),
                "session": os.environ.get("AGENT_BOARD_SESSION", "")}
    elif len(argv) >= 2 and argv[0] == "add" and argv[1] != "--draft":
        body = {"action": "add", "title": argv[1], "text": " ".join(argv[2:]).strip(), "session": os.environ.get("AGENT_BOARD_SESSION", "")}
    elif len(argv) >= 3 and argv[:2] == ["add", "--draft"]:
        try:  # ./agent-board робить cd у теку дошки, тож свою теку передає в AGENT_BOARD_CWD
            root = os.environ.get("AGENT_BOARD_CWD") or os.getcwd()
        except OSError:
            print("поточної теки вже немає", file=sys.stderr)
            return 1
        body = {"action": "draft", "root": root, "title": argv[2], "text": " ".join(argv[3:])}
    else:
        print(__doc__, file=sys.stderr)
        return 2
    host = f"127.0.0.1:{port}"
    conn = http.client.HTTPConnection("127.0.0.1", int(port), timeout=10)
    try:
        conn.request("POST", "/api/tasks/report", body=json.dumps(body).encode(),
                     headers={"Content-Type": "application/json", "Origin": f"http://{host}", "Host": host})
        r = conn.getresponse()
        data = json.loads(r.read() or b"{}")
    except (OSError, ValueError) as exc:
        print(f"дошка не відповідає: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    if r.status != 200:
        print((data.get("error") if isinstance(data, dict) else None) or f"помилка {r.status}", file=sys.stderr)
        return 1
    print("записано на дошку")
    return 0
