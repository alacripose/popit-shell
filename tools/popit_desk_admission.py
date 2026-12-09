"""Admission and client witness for the popit payload, recorded as a receipt.

Two separate checks the family keeps apart:

* **admission** — a signed `popit.call-envelope/1` from the harness caller key is admitted by the
  desk path (`envelope.admit`, capability `desk.access`). The nonce is spent for real, so a replay
  is refused; the receipt carries the caller fingerprint, the nonce and the nonce file digest.
* **client witness** — the CUA kit's own observation of the served surface (rect, capture digest,
  findings) read from `artifacts/receipts/ui-audit-kit.json`. It is a witness of the bytes the
  package signs, not a restatement of the audit.

    python tools/popit_desk_admission.py

Writes `artifacts/receipts/popit-desk-admission.json`.
"""
from __future__ import annotations

import datetime
import json
import pathlib
import secrets
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from blake3 import blake3  # noqa: E402

import envelope  # noqa: E402

RECEIPT = ROOT / "artifacts" / "receipts" / "popit-desk-admission.json"
SCHEMA = "popit.desk-admission/1"
KEY = ROOT / "runlogs" / "toast" / "callers" / "buffy.key"
PUBLIC = ROOT / "runlogs" / "toast" / "callers" / "buffy.pem"
TRUST = ROOT / "runlogs" / "toast" / "envelope-trust.json"
NONCES = ROOT / "runlogs" / "toast" / "envelope-nonces.json"
AUDIT = ROOT / "artifacts" / "receipts" / "ui-audit-kit.json"


def iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def main() -> int:
    refusals: list[dict] = []
    now = datetime.datetime.now(datetime.timezone.utc)
    payload = {
        "name": "Buffy harness",
        "agent": "buffy-harness",
        "endpoint": "https://127.0.0.1:8790",
        "capabilities": ["call.join", "desk.access"],
        "issued_at": envelope.iso(now),
        "expires_at": envelope.iso(now + datetime.timedelta(minutes=5)),
        "nonce": secrets.token_hex(16),
        "public_key": PUBLIC.read_text(encoding="utf-8"),
    }
    signed = envelope.sign(payload, KEY)
    admission = {}
    try:
        admission = envelope.admit(signed, trust_path=TRUST, nonce_path=NONCES,
                                  capability="desk.access")
    except envelope.Refused as error:
        refusals.append(error.as_dict())
    replay = ""
    try:
        envelope.admit(signed, trust_path=TRUST, nonce_path=NONCES, capability="desk.access")
        replay = "accepted"
        refusals.append({"code": "nonce-replay-accepted", "detail": payload["nonce"]})
    except envelope.Refused as error:
        replay = error.code

    audit = json.loads(AUDIT.read_text(encoding="utf-8")) if AUDIT.is_file() else {}
    rows = [row for row in (audit.get("rows") or []) if row.get("state") == "passed"]
    witness = {
        "source": AUDIT.relative_to(ROOT).as_posix(),
        "audit_digest": audit.get("digest") or "",
        "at": audit.get("at"),
        "surfaces": [{"app": row.get("app"), "identity": row.get("identity"),
                      "capture": (row.get("observed") or {}).get("capture"),
                      "capture_digest": (row.get("observed") or {}).get("digest"),
                      "findings": len(row.get("findings") or [])} for row in rows],
    }
    if not rows:
        refusals.append({"code": "client-witness-absent", "detail": AUDIT.as_posix()})
    receipt = {
        "schema": SCHEMA, "at": iso(),
        "envelope": {key: value for key, value in signed.items() if key != "signature"},
        "signature_digest": "blake3:" + blake3(str(signed.get("signature")).encode("utf-8")).hexdigest(),
        "admission": admission,
        "replay_attempt": replay,
        "trust_root_digest": "blake3:" + blake3(TRUST.read_bytes()).hexdigest(),
        "nonce_book_digest": "blake3:" + blake3(NONCES.read_bytes()).hexdigest() if NONCES.is_file() else "",
        "client_witness": witness,
        "refusals": refusals,
    }
    receipt["state"] = "held" if not refusals and admission.get("admitted") and replay == "envelope-replay" else "refused"
    body = {key: value for key, value in receipt.items() if key != "digest"}
    receipt["digest"] = "blake3:" + blake3(json.dumps(body, sort_keys=True, separators=(",", ":"),
                                                     ensure_ascii=False).encode("utf-8")).hexdigest()
    RECEIPT.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT.write_text(json.dumps(receipt, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps({"state": receipt["state"], "digest": receipt["digest"],
                      "admitted": admission.get("admitted"), "caller": admission.get("caller"),
                      "fingerprint": admission.get("fingerprint"), "replay": replay,
                      "witness_surfaces": len(rows), "refusals": refusals}, indent=2))
    return 0 if receipt["state"] == "held" else 1


if __name__ == "__main__":
    raise SystemExit(main())
