"""Run popit-shell issue #1 through codemode and write the execution receipt.

Every act is a validated native tool call executed by `tools/cua_devkit.Dispatch` inside this
repository root. Nothing here shells out: the turn text below is the same protocol a model turn
uses (`{"tool": ..., "args": ...}` in a fenced `tool` block), and the kit refuses anything that
is not on its declared tool list.

The receipt is `artifacts/receipts/popit-issue-1-codemode.json`. It carries each call, each
result, the kit ledger chain, the Debian host probe and the digest of the receipt body.
"""
from __future__ import annotations

import datetime
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from blake3 import blake3  # noqa: E402

from tools.cua_devkit import harness  # noqa: E402
from tools.cua_devkit.ledger import Ledger  # noqa: E402

RECEIPT = ROOT / "artifacts" / "receipts" / "popit-issue-1-codemode.json"
SCHEMA = "popit.issue-1-codemode-receipt/1"

TURN = """Act on the popit-shell issue through the development kit.

```tool
[{"tool": "family_bring_forward", "args": {}},
 {"tool": "debian_probe", "args": {}},
 {"tool": "ledger_chain", "args": {}},
 {"tool": "run_script", "args": {"path": "tools/gate.py"}},
 {"tool": "run_script", "args": {"path": "tools/app_package_probe.py"}},
 {"tool": "run_script", "args": {"path": "tools/ui_audit_kit.py"}},
 {"tool": "civilian_learn", "args": {"store": "F:/Documents/deadlock-classic/runlogs/civ01/residents/civ01/knowledge.jsonl"}},
 {"tool": "kit_autology", "args": {}},
 {"tool": "done", "args": {}}]
```
"""


def digest(payload: dict) -> str:
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return "blake3:" + blake3(body).hexdigest()


def main() -> int:
    ledger = Ledger(ROOT)
    ledger.record("turn", code="popit-issue-1-codemode-opened",
                  authority="non-authoritative",
                  protocol="fenced tool block, kit dispatch only")
    turn = harness.kit_turn(TURN, ROOT)
    rows = []
    for call in turn["calls"]:
        result = call.get("result") or {}
        rows.append({
            "tool": call["tool"],
            "args": call["args"],
            "state": call["state"],
            "exit": result.get("exit"),
            "state_reported": result.get("state"),
            "refusal": result.get("refusal") or result.get("refused"),
            "detail": call.get("detail", ""),
            "stdout_tail": (result.get("stdout") or "")[-600:],
        })
    gate = next((row for row in rows if row["args"].get("path") == "tools/gate.py"), {})
    packages = next((row for row in rows if row["args"].get("path") == "tools/app_package_probe.py"), {})
    audit = next((row for row in rows if row["args"].get("path") == "tools/ui_audit_kit.py"), {})
    host = next((row for row in rows if row["tool"] == "debian_probe"), {})
    failures = []
    if turn["refusals"]:
        failures.extend(turn["refusals"])
    for row in rows:
        if row["state"] != "executed":
            failures.append({"code": "call-refused", "tool": row["tool"], "detail": row["detail"]})
        elif row["tool"] == "run_script" and row["exit"] not in (0,):
            failures.append({"code": "script-failed", "path": row["args"].get("path"), "exit": row["exit"]})
        elif row.get("refusal"):
            failures.append({"code": row["refusal"], "tool": row["tool"]})
    payload = {
        "schema": SCHEMA,
        "at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "issue": "alacripose/popit-shell#1",
        "protocol": "tools.cua_devkit native tool blocks",
        "turn": turn,
        "rows": rows,
        "gates": {
            "gate": {"exit": gate.get("exit"), "refusal": gate.get("refusal")},
            "app_package_probe": {"exit": packages.get("exit")},
            "ui_audit_kit": {"exit": audit.get("exit")},
            "debian_host": {"state": host.get("state_reported"), "refusal": host.get("refusal")},
        },
        "ledger": ledger.chain(),
        "refusals": failures,
    }
    payload["state"] = "held" if not failures and payload["ledger"]["state"] == "held" else "refused"
    payload["digest"] = digest({key: value for key, value in payload.items() if key != "digest"})
    RECEIPT.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    ledger.record("act", code="popit-issue-1-codemode", authority="non-authoritative",
                  state=payload["state"], digest=payload["digest"],
                  receipt=RECEIPT.relative_to(ROOT).as_posix())
    print(json.dumps({"state": payload["state"], "digest": payload["digest"],
                      "refusals": failures, "receipt": RECEIPT.as_posix(),
                      "gates": payload["gates"]}, indent=2))
    return 0 if payload["state"] == "held" else 1


if __name__ == "__main__":
    raise SystemExit(main())
