import argparse
import hashlib
import json
import os
import ssl
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCHEMA = "popit.steam-login/1"


def stamp():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def digest(row):
    raw = json.dumps(row, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def store(path, payload):
    body = {"schema": SCHEMA, "at": stamp(), **payload}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(body, indent=2, sort_keys=True) + "\n")
    temporary.replace(path)
    return body


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=5248)
    parser.add_argument("--token-file", required=True)
    parser.add_argument("--cert", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--out", default="/run/popit-steam-login.json")
    args = parser.parse_args(argv)
    token = Path(args.token_file).read_text(encoding="utf-8").strip()
    if not token:
        print(json.dumps({"ok": False, "refusal": "token-absent"}))
        return 2
    count = {"logins": 0}

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, body):
            raw = json.dumps(body, indent=2, sort_keys=True).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path.split("?", 1)[0] == "/health.json":
                self._send(200, {"ok": True, "schema": SCHEMA, "at": stamp(),
                                 "logins": count["logins"], "out": args.out,
                                 "tls": True})
                return
            self._send(404, {"ok": False, "refusal": "route-absent"})

        def do_POST(self):
            if self.path.split("?", 1)[0] != "/v1/steam-login":
                self._send(404, {"ok": False, "refusal": "route-absent"})
                return
            if self.headers.get("Authorization") != f"Bearer {token}":
                self._send(401, {"ok": False, "refusal": "bridge-token"})
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                self._send(400, {"ok": False, "refusal": "body-invalid"})
                return
            if length <= 0 or length > 65536:
                self._send(413, {"ok": False, "refusal": "body-invalid"})
                return
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send(400, {"ok": False, "refusal": "body-invalid"})
                return
            account = str(body.get("account") or "").strip()
            password = str(body.get("password") or "")
            guard = str(body.get("guard") or "").strip()
            if not account or not password:
                self._send(400, {"ok": False, "refusal": "steam-login-incomplete"})
                return
            record = store(args.out, {"account": account, "password": password, "guard": guard})
            count["logins"] += 1
            public = {"schema": SCHEMA, "account_chars": len(account),
                      "password_chars": len(password), "guard_present": bool(guard),
                      "at": record["at"], "secret": "stored-0600"}
            self._send(200, {"ok": True, "receipt": digest(public), "stored": args.out,
                             "record": public})
            return

        def log_message(self, *_args):
            return

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(args.cert, args.key)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    print(json.dumps({"ok": True, "serving": f"https://{args.host}:{args.port}",
                      "out": args.out}), flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
