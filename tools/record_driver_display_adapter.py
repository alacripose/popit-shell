"""Record the host display adapter and the driver-carried Freebuff acts in the kit ledger.

    python tools/record_driver_display_adapter.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from blake3 import blake3

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.cua_devkit.ledger import Ledger  # noqa: E402

ADAPTER = Path("F:/Documents/civilian-restore/runlogs/driver/host_display.py")
PROBE = Path("F:/Documents/civilian-restore/probes/freebuff-driver-acts.json")
AUTHORITY = "F:/Documents/civilian-restore/logs/authority/2026-11-30-viewer-is-not-a-driver.jsonl"


def main() -> int:
    ledger = Ledger(ROOT)
    already = {row.get("code") for row in ledger.rows()}
    probe = json.loads(PROBE.read_text(encoding="utf-8")) if PROBE.is_file() else {}
    digest = "blake3:" + blake3(ADAPTER.read_bytes()).hexdigest() if ADAPTER.is_file() else ""
    rows = [
        ("act", dict(code="driver-display-adapter-wired",
                     module="/opt/cua-driver/tools/host_display.py",
                     module_digest=digest,
                     tools=["window.list", "window.focus", "screen.capture", "input.pointer",
                            "input.key", "input.type"],
                     route="POST /v1/tasks -> call_body -> Policy.authorize -> host_display",
                     display="DISPLAY=:0 on the physical Debian machine")),
        ("act", dict(code="driver-display-acts-held",
                     held_calls=len(probe.get("held_calls") or []),
                     refused_calls=list((probe.get("refused_calls") or {}).keys()),
                     captures=probe.get("captures"),
                     probe_digest=probe.get("digest"),
                     authority_row=AUTHORITY)),
        ("collision", dict(code="gui-act-without-driver-receipt",
                           detail="earlier Freebuff app acts on the Debian machine were raw xdotool and "
                                  "have no driver call row; they are kept as unreceipted acts",
                           authority_row=AUTHORITY)),
    ]
    written = []
    for kind, row in rows:
        if row["code"] in already:
            continue
        ledger.record(kind, authority="non-authoritative", **row)
        written.append(row["code"])
    print(json.dumps({"written": written, "head": ledger.chain()["head"],
                      "state": ledger.chain()["state"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
