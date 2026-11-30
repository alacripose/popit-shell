import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
import secrets
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "runlogs" / "bridge-toast"
UI = Path(__file__).resolve().parent / "ui.html"
LOCK = threading.Lock()
STATE = {}
RECEIPTS = RUN / "receipts.jsonl"


def stamp():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def digest(row):
    raw = json.dumps(row, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def write(path, body):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def receipt(kind, body):
    row = {"kind": kind, "at": stamp(), **body}
    row["digest"] = digest(row)
    with LOCK:
        RUN.mkdir(parents=True, exist_ok=True)
        with open(RECEIPTS, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        STATE.setdefault("receipts", []).append(row)
        STATE["receipts"] = STATE["receipts"][-12:]
    return row


def ensure_cert(folder):
    folder = Path(folder)
    cert = folder / "cert.pem"
    key = folder / "key.pem"
    if cert.is_file() and key.is_file():
        return cert, key
    folder.mkdir(parents=True, exist_ok=True)
    openssl = os.environ.get("OPENSSL") or "openssl"
    subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", str(key), "-out", str(cert), "-days", "30",
                    "-subj", "/CN=127.0.0.1",
                    "-addext", "subjectAltName=IP:127.0.0.1,DNS:localhost"],
                   check=True, capture_output=True)
    return cert, key


def validate_wish(body):
    if body.get("schema") != "popit.wish/1":
        return "wish-schema"
    if body.get("speech_act") != "request":
        return "wish-speech-act"
    content = body.get("content") or {}
    request = " ".join(str(content.get("request") or "").split())
    if not request:
        return "wish-empty"
    if len(request) > 2000:
        return "wish-too-long"
    if (body.get("provenance") or {}).get("authority") not in (None, "none"):
        return "wish-authority-claimed"
    return None


def forward_login(target, token, payload, ca):
    if not target:
        raise ValueError("bridge-target-absent")
    context = ssl.create_default_context(cafile=str(ca)) if ca else ssl.create_default_context()
    raw = json.dumps(payload, sort_keys=True).encode("utf-8")
    request = urllib.request.Request(str(target).rstrip("/") + "/v1/steam-login", data=raw,
                                     method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=30, context=context) as answer:
            return answer.status, json.loads(answer.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:300]
        return error.code, {"ok": False, "refusal": "receiver-http", "detail": detail}
    except (urllib.error.URLError, OSError) as error:
        return 0, {"ok": False, "refusal": "receiver-unreachable", "detail": str(error)[:300]}


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body, kind="application/json"):
        raw = body if isinstance(body, bytes) else json.dumps(body, indent=2, sort_keys=True).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if length <= 0 or length > 65536:
            return None
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._send(200, UI.read_bytes(), "text/html; charset=utf-8")
            return
        if path == "/api/state":
            self._send(200, {key: STATE.get(key) for key in
                             ("schema", "at", "url", "https", "tls", "debian", "window",
                              "wish", "receipts", "controls", "pid")})
            return
        if path == "/api/receipts":
            self._send(200, {"receipts": STATE.get("receipts", [])})
            return
        self._send(404, {"ok": False, "refusal": "route-absent"})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        body = self._body()
        if body is None:
            self._send(400, {"ok": False, "refusal": "body-invalid"})
            return
        if path == "/api/wish":
            problem = validate_wish(body)
            if problem:
                row = receipt("wish.refused", {"code": problem, "sender": body.get("sender")})
                self._send(409, {"ok": False, "refusal": problem, "receipt": row})
                return
            content = body.get("content") or {}
            task_id = "bridge-" + secrets.token_hex(8)
            answer = {"status": "accepted", "code": "wish-accepted", "task_id": task_id,
                      "intent": str(content.get("intent") or "build")[:40],
                      "request": " ".join(str(content.get("request")).split())[:2000],
                      "authority": "none", "executes": False}
            row = receipt("wish.accepted", {"task_id": task_id, "answer": answer,
                                            "sender": body.get("sender"),
                                            "scope": body.get("scope")})
            STATE["wish"] = {"task_id": task_id, "answer": answer, "receipt": row["digest"],
                             "at": row["at"]}
            write(RUN / "wish.json", STATE["wish"])
            self._send(200, {"ok": True, **answer, "receipt": row})
            return
        if path == "/api/login":
            account = str(body.get("account") or "").strip()
            password = str(body.get("password") or "")
            guard = str(body.get("guard") or "").strip()
            if not account or not password:
                self._send(400, {"ok": False, "refusal": "steam-login-incomplete"})
                return
            if len(account) > 128 or len(password) > 512 or len(guard) > 16:
                self._send(400, {"ok": False, "refusal": "steam-login-too-long"})
                return
            target = STATE.get("debian")
            token = STATE.get("token")
            ca = STATE.get("debian_ca")
            if not target:
                row = receipt("steam.login.refused", {"code": "bridge-target-absent"})
                self._send(409, {"ok": False, "refusal": "bridge-target-absent", "receipt": row})
                return
            status, answer = forward_login(target, token, {"account": account, "password": password,
                                                           "guard": guard}, ca)
            row = receipt("steam.login.forwarded", {
                "target": target, "debian_status": status, "accepted": bool(answer.get("ok")),
                "account_chars": len(account), "password_chars": len(password),
                "guard_present": bool(guard), "secret": "not-recorded"})
            if not answer.get("ok"):
                self._send(502, {"ok": False, "refusal": answer.get("refusal") or "bridge-forward-failed",
                                 "detail": answer.get("detail"), "receipt": row})
                return
            self._send(200, {"ok": True, "status": "sent", "receipt": row,
                             "debian": answer})
            return
        self._send(404, {"ok": False, "refusal": "route-absent"})

    def log_message(self, *_args):
        return


def window_bar(url):
    import tkinter as tk
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    width, height = 430, 54
    screen = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry(f"{width}x{height}+{screen[0] - width - 24}+{screen[1] - height - 64}")
    root.configure(bg="#0d1014")
    frame = tk.Frame(root, bg="#0d1014", highlightbackground="#2a333d", highlightthickness=1)
    frame.pack(fill="both", expand=True)
    dot = tk.Canvas(frame, width=18, height=18, bg="#0d1014", highlightthickness=0)
    dot.create_oval(4, 4, 14, 14, fill="#f0c454", outline="")
    dot.pack(side="left", padx=(10, 4), pady=16)
    label = tk.Label(frame, text="POPIT BRIDGE  ·  steam login", fg="#e8e6e1", bg="#0d1014",
                     font=("Consolas", 9), anchor="w")
    label.pack(side="left", fill="x", expand=True)
    status = tk.Label(frame, text="https", fg="#8d8b86", bg="#0d1014", font=("Consolas", 8))
    status.pack(side="left", padx=6)
    open_button = tk.Button(frame, text="Open", command=lambda: webbrowser.open(url),
                            bg="#1a2027", fg="#f0c454", relief="flat", font=("Consolas", 8),
                            activebackground="#232b34", activeforeground="#ffffff", bd=0, padx=8)
    open_button.pack(side="left", padx=4)
    close_button = tk.Button(frame, text="×", command=root.destroy, bg="#1a2027", fg="#d8695a",
                             relief="flat", font=("Consolas", 10), bd=0, padx=6)
    close_button.pack(side="left", padx=(0, 8))

    def report():
        try:
            hwnd = root.winfo_id()
            rect = wintypes.RECT()
            info = {"viewable": bool(root.winfo_viewable()), "topmost": True,
                    "geometry": root.geometry(), "hwnd": hwnd, "surface": "bar",
                    "height": height, "at": stamp()}
            ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
            info["rect"] = [rect.left, rect.top, rect.right, rect.bottom]
            info["visible"] = bool(ctypes.windll.user32.IsWindowVisible(hwnd))
            STATE["window"] = info
            write(RUN / "window.json", info)
        except Exception as error:
            STATE["window"] = {"error": type(error).__name__, "detail": str(error)[:200]}
        root.after(5000, report)

    root.after(300, report)
    root.mainloop()


def serve(port, debian, token_file, debian_ca, cert_dir, window, host):
    global STATE
    RUN.mkdir(parents=True, exist_ok=True)
    cert, key = ensure_cert(cert_dir)
    token = ""
    if token_file and Path(token_file).is_file():
        token = Path(token_file).read_text(encoding="utf-8").strip()
    STATE = {"schema": "popit.bridge-toast/1", "at": stamp(), "pid": os.getpid(),
             "https": True, "tls": {"cert": str(cert), "key": str(key)},
             "debian": debian, "debian_ca": str(debian_ca) if debian_ca else None,
             "token": token, "wish": None, "receipts": [], "window": None,
             "controls": ["wish", "steam account", "steam password", "steam guard",
                          "send to debian", "open", "close"]}
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(cert), str(key))
    server = ThreadingHTTPServer((host, int(port)), Handler)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    url = f"https://127.0.0.1:{int(port)}/"
    STATE["url"] = url
    write(RUN / "state.json", {key: STATE[key] for key in
                               ("schema", "at", "pid", "url", "https", "debian", "controls")})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    print(json.dumps({"ok": True, "url": url, "cert": str(cert), "debian": debian,
                      "window": window}), flush=True)
    if window:
        window_bar(url)
    else:
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
    server.shutdown()


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=5247)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--debian")
    parser.add_argument("--token-file")
    parser.add_argument("--debian-ca")
    parser.add_argument("--cert-dir", default=str(RUN / "tls"))
    parser.add_argument("--window", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        checks = [("wish-valid", validate_wish({"schema": "popit.wish/1", "speech_act": "request",
                                                 "content": {"request": "build"}}) is None),
                  ("wish-authority", validate_wish({"schema": "popit.wish/1",
                                                    "speech_act": "request",
                                                    "content": {"request": "build"},
                                                    "provenance": {"authority": "owner"}})
                   == "wish-authority-claimed"),
                  ("wish-empty", validate_wish({"schema": "popit.wish/1",
                                                "speech_act": "request",
                                                "content": {}}) == "wish-empty")]
        failed = [name for name, ok in checks if not ok]
        print(f"SELFTEST {'PASS' if not failed else 'FAIL'} {len(checks) - len(failed)}/{len(checks)}")
        return 0 if not failed else 1
    serve(args.port, args.debian, args.token_file, args.debian_ca, args.cert_dir,
          args.window, args.host)
    return 0


if __name__ == "__main__":
    sys.exit(main())
