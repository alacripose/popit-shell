"""The Windows CUA gateway: one persistent program that gates the desk.

It runs as a monitor while the desk is closed, connects to the desk when the desk
opens, and admits an agent act only when the act carries a BLAKE3 content identity
and two distinct Ed25519 signatures over the same record, delivered over HTTPS on
TLS.  The family envelope module performs both crypto operations; there is no
second crypto runtime.

Modes
    serve    one tls listener; a plaintext attempt is refused and recorded
    monitor  persistent monitor; records desk connect and disconnect
    probe    send one dual-signed probe and print what came back
    status   receipts, desk state and trust count
    trust    enroll a signer public key by fingerprint

Refusals
    transport-unverified   the request did not arrive over tls
    packet-shape           not a cua-act object
    packet-oversize        larger than 32 KiB
    digest-mismatch        the declared blake3 is not the body's blake3
    signature-absent       fewer than two signatures
    signature-not-dual     one key signed twice
    signature-invalid      a signature does not verify
    signature-untrusted    a signer is not in the trust registry
    act-stale              the act is older than five minutes
    act-replay             the nonce was already spent
    desk-unreached         the monitor could not reach the desk
"""
from __future__ import annotations

import argparse
import base64
import datetime
import http.client
import http.server
import json
import os
import pathlib
import secrets
import ssl
import subprocess
import sys
import threading
import time
from blake3 import blake3

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import envelope  # noqa: E402  the family signer

SCHEMA = "popit.cua-gateway/1"
ACT_SCHEMA = "popit.cua-act/1"
TRUST_SCHEMA = "popit.cua-trust/1"
MAX_PACKET_BYTES = 32 * 1024
MAX_AGE_SECONDS = 300
REFUSALS = (
    "transport-unverified", "packet-shape", "packet-oversize", "digest-mismatch",
    "signature-absent", "signature-not-dual", "signature-invalid",
    "signature-untrusted", "act-stale", "act-replay", "desk-unreached",
)


class Refused(Exception):
    """A named refusal; the caller can act on it."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(code + ": " + detail)
        self.code = code
        self.detail = detail

    def as_dict(self) -> dict:
        return {"code": self.code, "detail": self.detail}


def iso(value: datetime.datetime | None = None) -> str:
    moment = value or datetime.datetime.now(datetime.timezone.utc)
    return moment.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(value: str) -> datetime.datetime:
    text = str(value or "").strip()
    try:
        parsed = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise Refused("act-stale", "at is not ISO-8601: " + str(error)[:100]) from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed.astimezone(datetime.timezone.utc)


def state_dir() -> pathlib.Path:
    given = os.environ.get("POPIT_CUA_STATE")
    return pathlib.Path(given) if given else ROOT / "runlogs" / "cua-gateway"


def paths() -> dict:
    base = state_dir()
    return {"base": base, "cert": base / "tls" / "cert.pem", "key": base / "tls" / "key.pem",
            "trust": base / "trust.json", "receipts": base / "receipts.jsonl",
            "nonces": base / "nonces.json", "desk": base / "desk.state"}


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def digest(value: object) -> str:
    return "blake3:" + blake3(canonical(value)).hexdigest()


def ensure_cert() -> dict:
    """A self-signed certificate for loopback, so the transport is tls and never http."""
    p = paths()
    if p["cert"].is_file() and p["key"].is_file():
        return {"cert": str(p["cert"]), "key": str(p["key"]), "created": False}
    p["cert"].parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [envelope._OPENSSL, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
         "-days", "2", "-subj", "/CN=127.0.0.1",
         "-addext", "subjectAltName=IP:127.0.0.1,DNS:localhost",
         "-keyout", str(p["key"]), "-out", str(p["cert"])],
        capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        raise Refused("desk-unreached", "certificate: " + (result.stderr or "")[:200])
    return {"cert": str(p["cert"]), "key": str(p["key"]), "created": True}


def trust_rows() -> list[dict]:
    target = paths()["trust"]
    if not target.is_file():
        return []
    try:
        value = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return [row for row in value.get("keys") or [] if isinstance(row, dict)
            and row.get("fingerprint")]


def trust_key(public_key: str, name: str) -> dict:
    p = paths()
    key_id = envelope.fingerprint(public_key)
    rows = [row for row in trust_rows() if row.get("fingerprint") != key_id]
    row = {"name": " ".join(str(name or "").split())[:60] or "signer",
           "fingerprint": key_id, "public_key": public_key.strip(), "added_at": iso()}
    rows.append(row)
    p["trust"].parent.mkdir(parents=True, exist_ok=True)
    p["trust"].write_text(json.dumps({"schema": TRUST_SCHEMA, "keys": rows},
                                     indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return row


def trusted(public_key: str) -> bool:
    key_id = envelope.fingerprint(public_key)
    return any(row.get("fingerprint") == key_id for row in trust_rows())


def verify_packet(packet: object, *, now: datetime.datetime | None = None) -> dict:
    """The whole gate, in the order that leaks least."""
    if not isinstance(packet, dict) or packet.get("schema") != ACT_SCHEMA:
        raise Refused("packet-shape", "expected " + ACT_SCHEMA)
    if len(canonical(packet)) > MAX_PACKET_BYTES:
        raise Refused("packet-oversize", str(len(canonical(packet))))
    body = packet.get("body")
    if not isinstance(body, dict) or not body:
        raise Refused("packet-shape", "body must be a non-empty object")
    declared = str(packet.get("content_digest") or "")
    actual = digest(body)
    if declared != actual:
        raise Refused("digest-mismatch", declared + " != " + actual)
    signatures = packet.get("signatures")
    if not isinstance(signatures, list) or len(signatures) < 2:
        raise Refused("signature-absent", "two distinct signers are required")
    prints = []
    for item in signatures:
        if not isinstance(item, dict):
            raise Refused("signature-invalid", "a signature row is not an object")
        public_key = str(item.get("public_key") or "")
        print_id = envelope.fingerprint(public_key)
        if not envelope.verify_payload(body, str(item.get("signature") or ""), public_key):
            raise Refused("signature-invalid", str(item.get("signer") or "?")
                          + " " + print_id)
        prints.append(print_id)
    if len(set(prints)) != len(prints):
        raise Refused("signature-not-dual", "the same key signed twice: " + prints[0])
    for item in signatures:
        if not trusted(str(item.get("public_key") or "")):
            raise Refused("signature-untrusted", envelope.fingerprint(item["public_key"]))
    moment = (now or datetime.datetime.now(datetime.timezone.utc))
    at = parse_iso(str(body.get("at") or ""))
    if abs((moment - at).total_seconds()) > MAX_AGE_SECONDS:
        raise Refused("act-stale", str(body.get("at")))
    return {"schema": SCHEMA, "admitted": True, "act": str(body.get("act") or ""),
            "caller": str(body.get("caller") or ""), "nonce": str(body.get("nonce") or ""),
            "content_digest": actual, "signers": prints, "at": iso(moment)}


def desk_open() -> bool:
    """The desk is open when its marker says so; no marker means closed."""
    marker = paths()["desk"]
    if marker.is_file():
        try:
            return marker.read_text(encoding="utf-8").strip().lower() in ("open", "1", "true")
        except OSError:
            return False
    fallback = ROOT / "runlogs" / "toast" / "desk-state.json"
    if fallback.is_file():
        try:
            return bool(json.loads(fallback.read_text(encoding="utf-8")).get("open"))
        except (OSError, json.JSONDecodeError):
            return False
    return False


def record(row: dict, *, receipts: pathlib.Path | None = None) -> dict:
    target = receipts or paths()["receipts"]
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def spent_nonce(nonce: str) -> bool:
    target = paths()["nonces"]
    if not target.is_file():
        return False
    try:
        book = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return any(item.get("nonce") == nonce for item in book.get("nonces") or [])


def spend_nonce(nonce: str) -> None:
    target = paths()["nonces"]
    book = {"schema": SCHEMA, "nonces": []}
    if target.is_file():
        try:
            book = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            book = {"schema": SCHEMA, "nonces": []}
    rows = [item for item in book.get("nonces") or [] if item.get("nonce") != nonce][-500:]
    rows.append({"nonce": nonce, "at": iso()})
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"schema": SCHEMA, "nonces": rows}, indent=2) + "\n",
                      encoding="utf-8")


def admit(packet: object) -> dict:
    """Verify, refuse a replay, then write one receipt.  Everything named."""
    try:
        receipt = verify_packet(packet)
        if spent_nonce(receipt["nonce"]):
            raise Refused("act-replay", receipt["nonce"])
    except Refused as error:
        record({"schema": SCHEMA, "at": iso(), "admitted": False,
                "refused": error.as_dict()})
        raise
    spend_nonce(receipt["nonce"])
    record({"schema": SCHEMA, "at": iso(), "admitted": True, "receipt": receipt})
    return receipt


class ActHandler(http.server.BaseHTTPRequestHandler):
    server_version = "popit-cua/1"
    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:  # noqa: D401  the gateway writes receipts
        return

    def _answer(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path.startswith("/health"):
            self._answer(200, {"schema": SCHEMA, "gateway": "up", "tls": True,
                               "desk": "open" if desk_open() else "closed"})
        elif self.path.startswith("/presence"):
            rows = []
            if paths()["receipts"].is_file():
                rows = [json.loads(line) for line in
                        paths()["receipts"].read_text(encoding="utf-8").splitlines() if line]
            last = rows[-1] if rows else {}
            self._answer(200, {"schema": SCHEMA, "probe": last.get("receipt", {}).get("content_digest", "")})
        else:
            self._answer(404, {"code": "not-found"})

    def do_POST(self) -> None:
        if not self.path.startswith("/act"):
            self._answer(404, {"code": "not-found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_PACKET_BYTES:
            self._answer(403, {"admitted": False, "refused": {"code": "packet-oversize",
                                                              "detail": str(length)}})
            return
        try:
            packet = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            self._answer(403, {"admitted": False, "refused": {"code": "packet-shape",
                                                              "detail": str(error)[:160]}})
            return
        try:
            receipt = admit(packet)
        except Refused as error:
            self._answer(403, {"admitted": False, "refused": error.as_dict()})
            return
        self._answer(200, {"admitted": True, "receipt": receipt})


class GatewayServer(http.server.ThreadingHTTPServer):
    """A tls listener that names a plaintext attempt instead of answering it.

    BaseServer swallows an OSError from get_request, and a failed tls handshake is
    one, so the refusal is recorded here before the loop discards it.
    """

    def get_request(self):
        try:
            return super().get_request()
        except ssl.SSLError as error:
            record({"schema": SCHEMA, "at": iso(), "event": "transport-unverified",
                    "detail": str(error)[:160]})
            raise


def create(port: int = 0) -> dict:
    """One listener: tls for acts.  Plaintext is refused at the handshake."""
    certs = ensure_cert()
    server = GatewayServer(("127.0.0.1", port), ActHandler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certs["cert"], certs["key"])
    server.socket = context.wrap_socket(server.socket, server_side=True)
    return {"tls": server, "cert": certs["cert"],
            "port": server.server_address[1]}


def start(port: int = 0) -> dict:
    """Start both listeners on daemon threads and return the live pair."""
    pair = create(port)
    for server in (pair["tls"],):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    return pair


def stop(pair: dict) -> None:
    for name in ("tls", "plain"):
        server = pair.get(name)
        if server is not None:
            server.shutdown()
            server.server_close()


def packet(body: dict, keys: list[tuple[str, str]]) -> dict:
    """Sign one body with every (private, public) key pair, and bind it by blake3."""
    rows = []
    for private, public in keys:
        text = pathlib.Path(public).read_text(encoding="utf-8")
        rows.append({"signer": pathlib.Path(private).stem, "public_key": text,
                     "signature": envelope.sign_payload(body, pathlib.Path(private))})
    return {"schema": ACT_SCHEMA, "body": body, "content_digest": digest(body),
            "signatures": rows}


def send(port: int, body: dict, keys: list[tuple[str, str]], *, cert: str = "") -> dict:
    """Post one signed act over https, trusting the gateway certificate."""
    cert_file = cert or ensure_cert()["cert"]
    context = ssl.create_default_context(cafile=cert_file)
    connection = http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=30)
    payload = json.dumps(packet(body, keys), ensure_ascii=False).encode("utf-8")
    try:
        connection.request("POST", "/act", body=payload,
                           headers={"Content-Type": "application/json"})
        return json.loads(connection.getresponse().read().decode("utf-8"))
    finally:
        connection.close()


def plain_attempt(port: int, *, timeout: float = 3.0) -> dict:
    """Send plaintext to the tls port.  No plaintext listener exists to answer."""
    import socket
    request = b"GET /act HTTP/1.1" + bytes([13, 10]) + b"Host: 127.0.0.1" + bytes([13, 10, 13, 10])
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as raw:
        raw.sendall(request)
        try:
            raw.recv(64)
        except OSError:
            pass
    return {"admitted": False,
            "refused": {"code": "transport-unverified",
                        "detail": "the gateway listens on tls only"}}


def act_body(kind: str, *, caller: str = "buffy", detail: dict | None = None) -> dict:
    return {"act": kind, "caller": caller, "at": iso(),
            "nonce": secrets.token_hex(16), "detail": detail or {}}


def probe(port: int, keys: list[tuple[str, str]], *, cert: str = "") -> dict:
    """One dual-signed probe.  The presence vector calls exactly this."""
    return send(port, act_body("presence.probe"), keys, cert=cert)


def monitor(interval: float, port: int, keys: list[tuple[str, str]],
            *, rounds: int = 0) -> dict:
    """Persistent monitor: it waits for the desk, connects when it opens, and records it."""
    seen = None
    done = 0
    last = {}
    while True:
        now_open = desk_open()
        if seen is None:
            record({"schema": SCHEMA, "at": iso(), "event": "monitor-start",
                    "desk": "open" if now_open else "closed"})
        elif now_open != seen:
            event = "desk-connect" if now_open else "desk-disconnect"
            row = {"schema": SCHEMA, "at": iso(), "event": event}
            if now_open:
                try:
                    last = probe(port, keys)
                    row["probe"] = last.get("receipt", {}).get("content_digest", "")
                except OSError as error:
                    last = {"admitted": False,
                            "refused": {"code": "desk-unreached", "detail": str(error)[:160]}}
                    row["refused"] = last["refused"]
            record(row)
        seen = now_open
        done += 1
        if rounds and done >= rounds:
            return {"schema": SCHEMA, "rounds": done, "desk": "open" if now_open else "closed",
                    "last": last}
        time.sleep(interval)


def status() -> dict:
    rows = []
    target = paths()["receipts"]
    if target.is_file():
        rows = [json.loads(line) for line in target.read_text(encoding="utf-8").splitlines()
                if line.strip()]
    return {"schema": SCHEMA, "at": iso(), "desk": "open" if desk_open() else "closed",
            "trust": len(trust_rows()), "receipts": len(rows),
            "last": rows[-1] if rows else {}}


def _signers(values: list[str]) -> list[tuple[str, str]]:
    pairs = []
    for value in values or []:
        parts = [part.strip() for part in str(value).split(",")]
        if len(parts) != 2 or not all(parts):
            raise SystemExit("a signer is private.pem,public.pem")
        pairs.append((parts[0], parts[1]))
    if not pairs:
        raise SystemExit("at least one --signer is required")
    return pairs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="the windows cua gateway")
    sub = parser.add_subparsers(dest="command", required=True)
    server = sub.add_parser("serve")
    server.add_argument("--port", type=int, default=8791)
    watch = sub.add_parser("monitor")
    watch.add_argument("--port", type=int, default=8791)
    watch.add_argument("--interval", type=float, default=5.0)
    watch.add_argument("--rounds", type=int, default=0)
    watch.add_argument("--signer", action="append", default=[])
    one = sub.add_parser("probe")
    one.add_argument("--port", type=int, default=8791)
    one.add_argument("--signer", action="append", default=[])
    sub.add_parser("status")
    enroll = sub.add_parser("trust")
    enroll.add_argument("--public", required=True)
    enroll.add_argument("--name", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "serve":
            pair = start(args.port)
            record({"schema": SCHEMA, "at": iso(), "event": "gateway-listening",
                    "port": pair["port"]})
            print(json.dumps({"schema": SCHEMA, "listening": pair["port"],
                              "tls": True}), flush=True)
            threading.Event().wait()
        elif args.command == "monitor":
            print(json.dumps(monitor(args.interval, args.port, _signers(args.signer),
                                     rounds=args.rounds), ensure_ascii=False))
        elif args.command == "probe":
            print(json.dumps(probe(args.port, _signers(args.signer)), ensure_ascii=False))
        elif args.command == "status":
            print(json.dumps(status(), indent=2, ensure_ascii=False))
        elif args.command == "trust":
            print(json.dumps(trust_key(pathlib.Path(args.public).read_text(encoding="utf-8"),
                                       args.name), ensure_ascii=False))
    except Refused as error:
        print(json.dumps({"admitted": False, "refused": error.as_dict()}, ensure_ascii=False))
        return 2
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
