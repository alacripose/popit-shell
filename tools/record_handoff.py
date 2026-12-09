"""Record the mission handoff to the Debian Freebuff Desktop in the kit ledger.

    python tools/record_handoff.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.cua_devkit.ledger import Ledger  # noqa: E402

RECEIPT = ROOT / "artifacts" / "handoffs" / "2026-11-30-debian-freebuff.json"


def main() -> int:
    receipt = json.loads(RECEIPT.read_text(encoding="utf-8")) if RECEIPT.is_file() else {}
    ledger = Ledger(ROOT)
    rows = list(ledger.rows())
    codes = {row.get("code") for row in rows}
    if "debian-freebuff-handoff" in codes:
        previous = [row for row in rows if row.get("code") == "debian-freebuff-handoff"][-1]
        if previous.get("receipt_digest") == receipt.get("digest"):
            print(json.dumps({"already": True, "head": ledger.chain()["head"],
                              "state": ledger.chain()["state"]}, indent=2))
            return 0
        ledger.record("act", code="debian-freebuff-handoff-update", authority="non-authoritative",
                      previous_digest=previous.get("receipt_digest"),
                      receipt_digest=receipt.get("digest"), state=receipt.get("state"),
                      session=receipt.get("session"),
                      refusals=[row.get("code") for row in receipt.get("refusals") or []])
        print(json.dumps({"updated": True, "head": ledger.chain()["head"],
                          "state": ledger.chain()["state"]}, indent=2))
        return 0
    ledger.record("act", code="debian-freebuff-handoff", authority="non-authoritative",
                  viewer=receipt.get("viewer"), windows=len(receipt.get("windows") or []),
                  captures=list((receipt.get("captures") or {}).keys()),
                  receipt_digest=receipt.get("digest"), state=receipt.get("state"))
    ledger.record("collision", code="desktop-session-signed-out", authority="non-authoritative",
                  detail="the Debian orchestrator answers 401 on /api/account and /api/health, no auth "
                         "file exists, and the UI shows 'Start your first project' while the store lists "
                         "the 11 projects as location=cloud for account "
                         "d4b8ea3a-69ec-4469-a594-544ce07ae801; the handoff cannot land inside a thread "
                         "until that app is signed in",
                  receipt_digest=receipt.get("digest"))
    print(json.dumps({"head": ledger.chain()["head"], "state": ledger.chain()["state"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
