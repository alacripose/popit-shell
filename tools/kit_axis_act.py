"""A ticketed, driver-carried act: the Debian Axis issues the ticket, the secure driver runs it.

The kit does not self-authorize. This script does the family sequence in order and writes the
receipt it earns:

1. register this desktop as a `cua-node` driver on the Debian Axis (`/api/axis/drivers`) with its
   revision and the capabilities it declares;
2. attest that driver (`/api/axis/attest`) naming the kit's own autology digest as the verifier;
3. ask the Axis for a ticket for exactly one declared action (`/api/axis/tickets`);
4. carry the act through the TLS driver on 127.0.0.1:8790 with the signed envelope client
   (`runlogs/driver/secure_client.py`), so the driver's journal names the caller fingerprint;
5. present the act and its ticket back to the Axis (`/api/axis/act`) for the receipt;
6. write `artifacts/receipts/kit-axis-act.json` with every step and its named refusal.

    python tools/kit_axis_act.py tools.list '{}'
    python tools/kit_axis_act.py test.run '{"path": "tools/gate.py"}'
"""
from __future__ import annotations

import datetime
import json
import pathlib
import shlex
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "runlogs" / "driver"))

from blake3 import blake3  # noqa: E402

import secure_client  # noqa: E402

RECEIPT = ROOT / "artifacts" / "receipts" / "kit-axis-act.json"
SCHEMA = "popit.kit-axis-act/1"
AXIS = "http://127.0.0.1:8787"
DRIVER = "desktop-cua-node"
DISTRO = "Debian"
REVISION = "2026.11.30"
CAPABILITIES = ["tools.list", "test.run", "command.run", "file.read", "fs.read", "suite.run"]


def iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def axis_post(path: str, body: dict) -> dict:
    sys.path.insert(0, str(ROOT))
    from tools.cua_devkit.debian import Debian
    from tools.cua_devkit.ledger import Ledger
    command = (f"curl -s -m 8 -X POST {AXIS}{path} -H 'content-type: application/json' "
               f"-d {shlex.quote(json.dumps(body))}")
    row = Debian(Ledger(ROOT))._exec(command)
    text = (row.get("stdout") or "").strip()
    try:
        return json.loads(text) if text else {"refused": "axis-empty",
                                               "detail": (row.get("stderr") or "")[-200:]}
    except ValueError:
        return {"refused": "axis-body", "detail": text[:300]}


def kit_digest() -> str:
    unit = ROOT / "tools" / "cua_devkit" / "debian.py"
    return "blake3:" + blake3(unit.read_bytes()).hexdigest()


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    tool = sys.argv[1]
    args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    refusals: list[dict] = []
    steps: dict = {}
    steps["driver"] = axis_post("/api/axis/drivers", {
        "id": DRIVER, "kind": "cua-node", "revision": REVISION, "capabilities": CAPABILITIES})
    if steps["driver"].get("refused") and steps["driver"]["refused"] != "driver-duplicate":
        refusals.append({"step": "driver", "code": steps["driver"]["refused"],
                         "detail": steps["driver"].get("why") or steps["driver"].get("detail")})
    expires = int(datetime.datetime.now(datetime.timezone.utc).timestamp() * 1000) + 3_600_000
    steps["attest"] = axis_post("/api/axis/attest", {
        "driver": DRIVER, "verifier": "tools.cua_devkit.debian " + kit_digest(), "expiresAt": expires})
    if steps["attest"].get("refused"):
        refusals.append({"step": "attest", "code": steps["attest"]["refused"],
                         "detail": steps["attest"].get("why")})
    steps["ticket"] = axis_post("/api/axis/tickets", {
        "driver": DRIVER, "action": tool, "scope": "device"})
    if steps["ticket"].get("refused"):
        refusals.append({"step": "ticket", "code": steps["ticket"]["refused"],
                         "detail": steps["ticket"].get("why")})
    answer = {}
    if not refusals:
        try:
            answer = secure_client.call(tool, args)
        except Exception as error:  # noqa: BLE001 - the driver's refusal is the record
            refusals.append({"step": "driver-call", "code": "driver-call-failed",
                             "detail": str(error)[:300]})
    if answer.get("refused"):
        refusals.append({"step": "driver-call", "code": answer["refused"],
                         "detail": answer.get("detail") or answer.get("why")})
    ticket = steps["ticket"].get("ticket") or {}
    if not refusals and ticket.get("id"):
        steps["act"] = axis_post("/api/axis/act", {
            "driver": DRIVER, "ticket": ticket["id"], "action": tool,
            "scope": ticket.get("scope"), "result": {"tool": tool, "args": args,
                                                     "answer": answer.get("result", answer)}})
        if steps["act"].get("refused"):
            refusals.append({"step": "act", "code": steps["act"]["refused"],
                             "detail": steps["act"].get("why")})
    payload = {"schema": SCHEMA, "at": iso(), "tool": tool, "args": args, "steps": steps,
               "answer": answer, "refusals": refusals,
               "cert_digest": "blake3:" + blake3((ROOT / "runlogs" / "toast" / "phone-cert.pem")
                                                .read_bytes()).hexdigest()}
    payload["state"] = "held" if not refusals else "refused"
    body = {key: value for key, value in payload.items() if key != "digest"}
    payload["digest"] = "blake3:" + blake3(json.dumps(body, sort_keys=True, separators=(",", ":"),
                                                      ensure_ascii=False).encode("utf-8")).hexdigest()
    RECEIPT.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps({"state": payload["state"], "digest": payload["digest"],
                      "ticket": ticket, "receipt_row": steps.get("act", {}).get("receipt"),
                      "refusals": refusals,
                      "answer_head": json.dumps(answer)[:400]}, indent=2))
    return 0 if payload["state"] == "held" else 1


if __name__ == "__main__":
    raise SystemExit(main())
