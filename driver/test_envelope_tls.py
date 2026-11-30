"""Prove the signed call path over TLS: ed25519 envelope plus blake3 digest, no shared secret.

    python driver/test_envelope_tls.py

A loopback HTTPS server accepts one signed call, verifies the blake3 digest of the call body, and
admits the ed25519 envelope against a trust registry it was given. The keys and certificate are
generated in a temporary directory for this run and never written into the tree; the runner needs
the `openssl` binary the repository already requires (`envelope.py` shells out to it) and `blake3`
from `requirements.txt`.

Refused, each by name: a body whose digest does not match, a replayed envelope (single-use nonce),
and a plain-HTTP request to the TLS port.
"""

from __future__ import annotations

import json
import pathlib
import ssl
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import envelope  # noqa: E402
from blake3 import blake3  # noqa: E402

SCHEMA = "popit.call-envelope/1"


def digest_of(value: object) -> str:
    blob = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "blake3:" + blake3(blob).hexdigest()


def openssl_binary() -> str:
    found = envelope._find_openssl()[0]
    return found


def make_certificate(folder: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path]:
    key = folder / "server.key"
    cert = folder / "server.crt"
    subprocess.run([openssl_binary(), "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", str(key), "-out", str(cert), "-days", "1",
                    "-subj", "/CN=127.0.0.1",
                    "-addext", "subjectAltName=IP:127.0.0.1"],
                   check=True, capture_output=True, timeout=120)
    return cert, key


def make_envelope(folder: pathlib.Path, nonce: str) -> tuple[dict, pathlib.Path]:
    private = folder / "caller.key"
    public = folder / "caller.pem"
    envelope.keygen(private, public)
    trust = folder / "envelope-trust.json"
    envelope.trust_key(public.read_text(encoding="utf-8"), "tls-gate-caller", trust)
    now = envelope.utc_now()
    body = {
        "schema": SCHEMA,
        "name": "tls-gate-caller",
        "agent": "devkit-ci",
        "endpoint": "https://127.0.0.1/",
        "capabilities": ["call.join"],
        "issued_at": envelope.iso(now),
        "expires_at": envelope.iso(now + __import__("datetime").timedelta(minutes=10)),
        "nonce": nonce,
        "public_key": public.read_text(encoding="utf-8"),
    }
    return envelope.sign(body, private), trust


def build_server(trust: pathlib.Path, nonces: pathlib.Path, results: dict) -> HTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            digest = body.get("digest")
            call = body.get("call") or {}
            if digest != digest_of(call):
                results["digest_mismatch"] = True
                self._send(409, {"error": "digest-mismatch"})
                return
            try:
                facts = envelope.admit(body.get("envelope") or {}, trust_path=trust,
                                       nonce_path=nonces, capability="call.join")
            except envelope.Refused as refusal:
                results[refusal.code] = True
                self._send(409, {"error": refusal.code})
                return
            results["admitted"] = facts["caller"]
            self._send(200, {"admitted": True, "caller": facts["caller"], "digest": digest})

        def _send(self, code: int, payload: dict) -> None:
            blob = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(blob)))
            self.end_headers()
            self.wfile.write(blob)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    return server


def main() -> int:
    results: dict = {}
    with tempfile.TemporaryDirectory() as raw:
        folder = pathlib.Path(raw)
        cert, key = make_certificate(folder)
        call = {"call_id": "ci-tls-1", "tool": "fs.read", "args": {"path": "README.md"}}
        signed, trust = make_envelope(folder, nonce="a" * 32)
        nonces = folder / "envelope-nonces.json"
        server = build_server(trust, nonces, results)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certfile=str(cert), keyfile=str(key))
        server.socket = context.wrap_socket(server.socket, server_side=True)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        client = ssl.create_default_context(cafile=str(cert))
        base = f"https://127.0.0.1:{port}"
        checks = {}

        def post(payload: dict) -> tuple[int, dict]:
            request = urllib.request.Request(base + "/v1/tasks", method="POST",
                                             data=json.dumps(payload).encode("utf-8"),
                                             headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(request, timeout=10, context=client) as response:
                    return response.status, json.loads(response.read() or b"{}")
            except urllib.error.HTTPError as error:
                return error.code, json.loads(error.read() or b"{}")

        status, body = post({"envelope": signed, "call": call, "digest": digest_of(call)})
        checks["tls_call_admitted"] = status == 200 and body.get("caller") == "tls-gate-caller"
        checks["blake3_digest_bound"] = body.get("digest") == digest_of(call)

        status, body = post({"envelope": signed, "call": call, "digest": "blake3:" + "0" * 64})
        checks["tampered_digest_refused"] = status == 409 and body.get("error") == "digest-mismatch"

        status, body = post({"envelope": signed, "call": call, "digest": digest_of(call)})
        checks["replayed_envelope_refused"] = status == 409 and body.get("error") == "envelope-replay"

        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/tasks", timeout=5)
            checks["plain_http_refused"] = False
        except (urllib.error.URLError, ssl.SSLError, ConnectionError, OSError):
            checks["plain_http_refused"] = True
        server.shutdown()
        server.server_close()
        checks["keys_outside_tree"] = not any(
            (ROOT / name).exists() for name in ("caller.key", "caller.pem", "server.key", "server.crt"))
    verdict = {"schema": "popit.driver-tls-gate/1", "checks": checks,
               "state": "held" if all(checks.values()) else "refused"}
    print(json.dumps(verdict, indent=1))
    return 0 if verdict["state"] == "held" else 1


if __name__ == "__main__":
    sys.exit(main())
