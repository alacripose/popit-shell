import datetime
import json
import os
import pathlib
import secrets
import ssl
import sys
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

import envelope  # noqa: E402
from blake3 import blake3  # noqa: E402

KEY = ROOT / "runlogs" / "toast" / "callers" / "buffy.key"
PUBLIC = ROOT / "runlogs" / "toast" / "callers" / "buffy.pem"
CERT = ROOT / "runlogs" / "toast" / "phone-cert.pem"
TRUST = ROOT / "runlogs" / "toast" / "envelope-trust.json"
URL = "https://127.0.0.1:8790/v1/tasks"
NONCE = secrets.token_hex(16)
_counter = [0]
_context = ssl.create_default_context(cafile=str(CERT))
_context.check_hostname = True


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def envelope_for() -> dict:
    now = datetime.datetime.now(datetime.timezone.utc)
    payload = {
        "name": "Buffy harness",
        "agent": "buffy-harness",
        "endpoint": "https://127.0.0.1:8790",
        "capabilities": ["call.join", "prose.repair"],
        "issued_at": envelope.iso(now),
        "expires_at": envelope.iso(now + datetime.timedelta(minutes=10)),
        "nonce": secrets.token_hex(16),
        "public_key": PUBLIC.read_text(encoding="utf-8"),
    }
    return envelope.sign(payload, KEY)


def call(tool: str, args: dict, call_id: str | None = None) -> dict:
    if call_id is None:
        _counter[0] += 1
        call_id = f"drive-{NONCE}-{_counter[0]:04d}"
    body_call = {"call_id": call_id, "tool": tool, "args": args}
    packet = {
        "envelope": envelope_for(),
        "call": body_call,
        "signature": envelope.sign_payload(body_call, KEY),
        "digest": "blake3:" + blake3(canonical(body_call)).hexdigest(),
    }
    request = urllib.request.Request(URL, data=json.dumps(packet).encode("utf-8"), method="POST")
    request.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(request, context=_context, timeout=900) as response:
        return json.loads(response.read().decode("utf-8"))


def read(path: str) -> str:
    result = call("fs.read", {"path": path})
    if result.get("status") != "ok":
        raise SystemExit(f"read refused {path}: {result.get('code')} {result.get('result')}")
    return result["result"]["content"]


def write(path: str, content: str) -> dict:
    result = call("fs.write", {"path": path, "content": content})
    if result.get("status") != "ok":
        raise SystemExit(f"write refused {path}: {result.get('code')} {result.get('result')}")
    return result


KIT_ROOT = pathlib.Path(os.environ.get("CUA_KIT") or pathlib.Path(__file__).resolve().parents[1])


def _sanitize(result: dict) -> dict:
    """Output that will enter a turn's context is stripped of envelope frames at the boundary."""
    payload = result.get("result")
    if not isinstance(payload, dict):
        return result
    if str(KIT_ROOT) not in sys.path:
        sys.path.insert(0, str(KIT_ROOT))
    try:
        from tools.cua_devkit import context as kit_context
    except ImportError:
        return result
    for key in ("stdout", "stderr"):
        raw = payload.get(key)
        if isinstance(raw, str) and raw:
            payload.setdefault(f"raw_{key}", raw)
            payload[key] = kit_context.strip_frames(raw)[0]
    return result


def shell(command: str, cwd: str, timeout_ms: int = 900000) -> dict:
    lowered = command.lower()
    if '[{"type":"json"' in command.replace(" ", ""):
        raise ValueError("envelope-frame-in-command: a driver command may not carry an envelope frame")
    if " -c " in lowered or lowered.strip().startswith("python -c") or "node -e" in lowered:
        raise ValueError("inline-probe-refused: write the probe to a script file and run the file")
    return _sanitize(call("shell.exec", {"command": command, "cwd": cwd, "timeout_ms": timeout_ms}))


def search(pattern: str, root: str) -> list:
    result = call("fs.search", {"pattern": pattern, "root": root})
    return (result.get("result") or {}).get("hits") or []
