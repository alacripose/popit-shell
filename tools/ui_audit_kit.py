from __future__ import annotations

import datetime
import hashlib
import json
import pathlib
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cua

PORT = 5307
TITLE = "popit toast · measurement"
APPS = ("settings", "springboard", "prose", "store", "refusal", "archive", "evidence", "bridge-toast",
        "dialin", "misalignment")
ROUTES = {
    "dialin": "/toast.html?uiaudit=1&app=dialin",
    "settings": "/toast.html?window=settings&uiaudit=1&app=settings",
    "springboard": "/phone.html?embedded=1&uiaudit=1&app=springboard",
    "prose": "/toast.html?window=prose&uiaudit=1&app=prose",
    "store": "/toast.html?window=store&uiaudit=1&app=store",
    "refusal": "/toast.html?window=refusal&uiaudit=1&app=refusal",
    "archive": "/toast.html?window=archive&uiaudit=1&app=archive",
    "evidence": "/toast.html?window=evidence&uiaudit=1&app=evidence",
    "bridge-toast": "/toast.html?window=bridge-toast&uiaudit=1&app=bridge-toast",
    "misalignment": "/toast.html?window=misalignment&uiaudit=1&app=misalignment",
}
AUDIT_STORE = ROOT / "runlogs" / "toast" / "apps" / "ui-audit.json"
RECEIPT = ROOT / "artifacts" / "receipts" / "ui-audit-kit.json"
LOG = ROOT / "runlogs" / "ui-audit-kit.log"
SCHEMA = "popit.ui-audit-kit/1"


def iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def http(path: str, body: dict | None = None, port: int = PORT,
         timeout: float = 40.0) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=data,
        method="POST" if body is not None else "GET",
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.loads(error.read() or b"{}")
        except (ValueError, OSError):
            return error.code, {}
    except (urllib.error.URLError, OSError):
        return 0, {}


def registry(port: int = 5207) -> dict:
    status, body = http("/api/toast/apps", None, port)
    return body if status == 200 else {}


def audit_row(app: str) -> dict:
    try:
        held = json.loads(AUDIT_STORE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return (held.get("apps") or {}).get(app) or {}


def listening(port: int, seconds: float = 45.0) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        with socket.socket() as probe:
            probe.settimeout(0.5)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.5)
    return False


def start() -> subprocess.Popen:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    handle = LOG.open("ab")
    command = [sys.executable, str(ROOT / "toast.py"), "--measure",
               "--port", str(PORT), "--archive-port", "5308",
               "--lan-port", "5309", "--https-port", "5310",
               "--window-https-port", "5311", "--remote-port", "5322",
               "--window-route", ROUTES[APPS[0]]]
    process = subprocess.Popen(command, cwd=str(ROOT), stdout=handle,
                               stderr=subprocess.STDOUT)
    return process


def stop(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                   capture_output=True, text=True, timeout=30)


def observe(app: str) -> dict:
    shot = cua.capture_window(TITLE)
    digest = "blake3:" + __import__("blake3").blake3(
        pathlib.Path(shot["path"]).read_bytes()).hexdigest()
    return {
        "schema": "popit.ui-audit-observation/1",
        "observer": "cua-kit",
        "title": str((shot.get("window") or {}).get("title") or ""),
        "rect": (shot.get("window") or {}).get("rect") or [],
        "width": shot.get("width"),
        "height": shot.get("height"),
        "capture": str(pathlib.Path(shot["path"]).relative_to(ROOT)).replace("\\", "/"),
        "sha256_16": shot.get("digest"),
        "digest": digest,
        "at": iso(),
        "app": app,
    }


def audit(app: str, seconds: float = 45.0) -> dict:
    asked = iso()
    status, body = http("/api/toast/window/audit", {"app": app})
    if status != 200 or not (body or {}).get("ok"):
        return {"app": app, "state": "refused", "at": asked,
                "detail": str((body or {}).get("refused") or body)}
    deadline = time.time() + seconds
    while time.time() < deadline:
        row = audit_row(app)
        if row.get("at") and row["at"] >= asked:
            observed = observe(app)
            time.sleep(1.2)
            observed["digest"] = observed["digest"]
            seen, reply = http("/api/toast/ui-audit/observed",
                               {"app": app, "observed": observed})
            if seen != 200:
                return {"app": app, "state": "refused", "at": asked,
                        "detail": json.dumps(reply)[:300]}
            live = (registry(PORT).get("apps") or {}).get(app) or {}
            return {"app": app, "state": str(live.get("ui_audit") or "pending"),
                    "at": row.get("at"), "revision": live.get("revision"),
                    "identity": live.get("identity"), "observed": observed,
                    "findings": row.get("findings") or [],
                    "route": ROUTES[app]}
        time.sleep(1.0)
    return {"app": app, "state": "no-measurement", "at": asked,
            "detail": json.dumps(audit_row(app))[:300]}


def main() -> int:
    process = start()
    try:
        if not listening(PORT):
            print("kit-shell-not-up: no listener on", PORT, file=sys.stderr)
            return 1
        ready = False
        deadline = time.time() + 120
        while time.time() < deadline:
            status, body = http("/api/toast/window/audit", {"app": APPS[0]})
            if status == 200 and (body or {}).get("ok"):
                ready = True
                break
            time.sleep(2)
        if not ready:
            print("kit-window-not-up: the measurement window did not accept an audit",
                  file=sys.stderr)
            return 1
        time.sleep(2)
        rows = []
        for app in APPS:
            row = audit(app)
            rows.append(row)
            print(f"{app}: {row['state']} rev={row.get('revision')} "
                  f"observed={(row.get('observed') or {}).get('digest', '')[:24]}")
        http("/api/toast/window/audit", {"app": "desk"})
        receipt = {
            "schema": SCHEMA, "at": iso(), "shell": f"http://127.0.0.1:{PORT}",
            "window": TITLE, "rows": rows,
            "passed": sorted(row["app"] for row in rows if row["state"] == "passed"),
            "refused": sorted(row["app"] for row in rows if row["state"] != "passed"),
        }
        RECEIPT.parent.mkdir(parents=True, exist_ok=True)
        RECEIPT.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n",
                           encoding="utf-8")
        return 0 if not receipt["refused"] else 1
    finally:
        stop(process)


if __name__ == "__main__":
    raise SystemExit(main())
