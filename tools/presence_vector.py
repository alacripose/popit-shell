"""Civilian presence vector: visible only while it can be actively probed.

The vector body is not a picture and not a window.  It is the evidence of a live
probe: a dual-signed act carried over tls to the cua gateway.  When probes stop
answering, presence withdraws and the record stops being authorized.  There is no
stale presence, because visibility is recomputed from the probe digest and its age
on every read rather than stored as a flag someone could leave set.

    record    writes the body from an admitted probe
    withdraw  removes authorization by name
    show      recomputes visibility; never trusts the stored flag alone
    probe     sends one dual-signed probe through the gateway
    sweep     probes on an interval, so presence stays authorized only while live

The gateway owns the crypto and the transport.  This module owns the presence
decision and the vector body.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from blake3 import blake3  # noqa: E402

import cua_gateway  # noqa: E402  the signed transport

SCHEMA = "popit.presence-vector/1"
TTL_SECONDS = 30
DIMENSIONS = 8


def iso(value: datetime.datetime | None = None) -> str:
    moment = value or datetime.datetime.now(datetime.timezone.utc)
    return moment.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(value: str) -> datetime.datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed.astimezone(datetime.timezone.utc)


def state_path() -> pathlib.Path:
    given = os.environ.get("POPIT_PRESENCE_STATE")
    base = pathlib.Path(given) if given else ROOT / "runlogs" / "presence"
    return base / "vector.json"


def body_from(probe_digest: str) -> list[float]:
    """The vector body: eight coordinates derived from the admitted probe digest."""
    raw = blake3(str(probe_digest or "").encode("utf-8")).digest()[:DIMENSIONS]
    return [round(byte / 255.0, 4) for byte in raw]


def read() -> dict:
    target = state_path()
    if not target.is_file():
        return {"schema": SCHEMA, "visible": False, "reason": "never-probed"}
    try:
        value = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"schema": SCHEMA, "visible": False, "reason": "unreadable"}
    return value if isinstance(value, dict) else {"schema": SCHEMA, "visible": False}


def write(state: dict) -> dict:
    target = state_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return state


def withdraw(reason: str, *, at: datetime.datetime | None = None) -> dict:
    return write({"schema": SCHEMA, "visible": False, "reason": reason,
                  "withdrawn_at": iso(at)})


def record(result: dict, *, at: datetime.datetime | None = None) -> dict:
    """Authorize presence from an admitted probe, or withdraw by the refusal's name."""
    now = at or datetime.datetime.now(datetime.timezone.utc)
    digest = str((result.get("receipt") or {}).get("content_digest") or "")
    if not result.get("admitted") or not digest:
        code = str((result.get("refused") or {}).get("code") or "probe-refused")
        return withdraw(code, at=now)
    return write({"schema": SCHEMA, "visible": True, "probed_at": iso(now),
                  "probe_digest": digest, "vector": body_from(digest),
                  "dimensions": DIMENSIONS, "ttl_seconds": TTL_SECONDS})


def authorized(state: dict, now: datetime.datetime | None = None) -> tuple[bool, str]:
    """Visibility is earned by a fresh, verifiable probe, never by the stored flag."""
    moment = now or datetime.datetime.now(datetime.timezone.utc)
    if not state.get("visible"):
        return False, str(state.get("reason") or "withdrawn")
    at = parse_iso(str(state.get("probed_at") or ""))
    if at is None:
        return False, "no-probe-time"
    age = (moment - at).total_seconds()
    if age > TTL_SECONDS:
        return False, "probe-stale"
    if age < -5:
        return False, "probe-in-future"
    if state.get("vector") != body_from(str(state.get("probe_digest") or "")):
        return False, "vector-mismatch"
    return True, "live-probe"


def show(now: datetime.datetime | None = None) -> dict:
    state = read()
    live, reason = authorized(state, now)
    return {"schema": SCHEMA, "visible": live, "reason": reason, "state": state}


def probe_once(port: int, keys: list[tuple[str, str]], *, cert: str = "",
               at: datetime.datetime | None = None) -> dict:
    return record(cua_gateway.probe(port, keys, cert=cert), at=at)


def sweep(port: int, keys: list[tuple[str, str]], interval: float, rounds: int,
          *, cert: str = "") -> list[dict]:
    out = []
    for _ in range(max(1, rounds)):
        probe_once(port, keys, cert=cert)
        out.append(show())
        if len(out) < max(1, rounds):
            time.sleep(interval)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="civilian presence, probe-gated")
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("probe")
    one.add_argument("--port", type=int, default=8791)
    one.add_argument("--signer", action="append", default=[])
    watch = sub.add_parser("sweep")
    watch.add_argument("--port", type=int, default=8791)
    watch.add_argument("--interval", type=float, default=20.0)
    watch.add_argument("--rounds", type=int, default=3)
    watch.add_argument("--signer", action="append", default=[])
    sub.add_parser("show")
    gone = sub.add_parser("withdraw")
    gone.add_argument("--reason", default="operator")
    args = parser.parse_args(argv)
    if args.command == "probe":
        print(json.dumps(probe_once(args.port, cua_gateway._signers(args.signer)),
                         ensure_ascii=False))
    elif args.command == "sweep":
        print(json.dumps(sweep(args.port, cua_gateway._signers(args.signer),
                               args.interval, args.rounds), indent=2, ensure_ascii=False))
    elif args.command == "show":
        print(json.dumps(show(), indent=2, ensure_ascii=False))
    elif args.command == "withdraw":
        print(json.dumps(withdraw(args.reason), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
