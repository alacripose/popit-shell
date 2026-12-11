"""Measure the delivered window's own readout for the store, then for Settings.

Run by the kit's `run_script`. It starts the desk itself with `--measure` (the measurement view is
the only window an audit may navigate), asks the shell to load each app's own route in that view,
reads `windowState` from the page the view is showing, and stops the desk again. Nothing is left
running and the owner's own window is never touched.
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
SHELL = "http://127.0.0.1:5307"
PORTS = ("--port", "5307", "--archive-port", "5308", "--lan-port", "5309",
         "--https-port", "5310", "--window-https-port", "5311")


def call(path: str, body: dict | None = None, timeout: float = 20.0) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(SHELL + path, data=data, method="POST" if body else "GET",
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            return reply.status, json.loads(reply.read() or b"{}")
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.loads(error.read() or b"{}")
        except (ValueError, OSError):
            return error.code, {}
    except OSError as error:
        return 0, {"refused": "shell-unreached", "detail": str(error)}


def value(key: str, seconds: float = 20.0) -> dict:
    deadline = time.time() + seconds
    while time.time() < deadline:
        time.sleep(0.7)
        _, reply = call(f"/api/toast/window/eval?id={key}")
        held = reply.get("value")
        if isinstance(held, str) and held:
            try:
                return json.loads(held)
            except json.JSONDecodeError:
                return {"raw": held}
    return {}


def audit(app: str) -> tuple[int, dict]:
    return call("/api/toast/window/audit", {"app": app}, timeout=40.0)


def measure(app: str) -> dict:
    status, reply = audit(app)
    if status != 200 or not reply.get("ok"):
        return {"app": app, "ok": False, "refused": reply.get("refused"),
                "detail": reply.get("detail")}
    time.sleep(8)
    _, asked = call("/api/toast/window/eval", {"name": "windowState"})
    key = str(asked.get("id") or "")
    state = value(key) if key else {}
    return {"app": app, "ok": True, "route": reply.get("route"),
            "mode": state.get("mode"), "name": state.get("name"),
            "identity": state.get("identity"), "panel": state.get("panel"),
            "toast": state.get("toast"), "surface": state.get("surface"),
            "detail": (f'mode "{state.get("mode") or ""}" · name "{state.get("name") or ""}" · '
                       f'panel {"true" if state.get("panel") else "false"} · '
                       f'toast {int(state.get("toast") or 0)}')}


def main() -> int:
    desk = subprocess.Popen([sys.executable, "toast.py", "--measure", "--no-remote",
                             "--probe-seconds", "1", *PORTS],
                            cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace")
    rows = []
    try:
        deadline = time.time() + 60
        while time.time() < deadline:
            status, _ = call("/api/toast/apps", timeout=5)
            if status == 200:
                break
            time.sleep(1)
        for app in ("store", "settings"):
            rows.append(measure(app))
        audit("desk")
        time.sleep(2)
    finally:
        desk.terminate()
        try:
            desk.wait(timeout=15)
        except subprocess.TimeoutExpired:
            desk.kill()
    payload = {"schema": "popit.store-render-measure/1",
               "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "rows": rows}
    target = ROOT / "artifacts" / "receipts" / "store-render-measure.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2))
    return 0 if all(row.get("ok") for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
