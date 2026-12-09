"""Record the ordering note sent after the corrected brief.

The corrected brief was queued *before* the superseded one, so the session would read the wrong brief
last. This note is the ledger's record that a third short message was sent to say which card governs, with
the sender's own call ids and the note's own digest.

    python tools/record_handoff_order_note.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.cua_devkit.ledger import Ledger  # noqa: E402

NOTE = (
    "Order note from the coordinator: the card queued after this one is the superseded first brief. Its "
    "counts are wrong (it says 16 rows each backed by a walk capture). The corrected card is the one to "
    "act on: 11 projects, 15 transcribed thread rows plus one placeholder, and the open refusals "
    "archived-rows-unreached, show-more-unexpanded, thread-draft-created, archive-state-partial."
)
NOTE_DIGEST = "blake3:acc5fb55e0bd7469553d66c120a728f2574c2d0badb36eaeeb0b50185b33f01a"
STEPS = [
    {"call_id": "ordernote-windows", "tool": "window.list", "status": "ok"},
    {"call_id": "ordernote-focus", "tool": "window.focus", "status": "ok"},
    {"call_id": "ordernote-cap-before", "tool": "screen.capture", "status": "ok"},
    {"call_id": "ordernote-click", "tool": "input.pointer", "status": "ok"},
    {"call_id": "ordernote-type", "tool": "input.type", "status": "ok"},
    {"call_id": "ordernote-cap-typed", "tool": "screen.capture", "status": "ok"},
    {"call_id": "ordernote-enter", "tool": "input.key", "status": "ok", "task_id": "task-0141"},
    {"call_id": "ordernote-cap-sent", "tool": "screen.capture", "status": "ok", "task_id": "task-0142"},
]
RENDERS = Path("F:/Documents/civilian-restore/artifacts/renders")


def main() -> int:
    ledger = Ledger(ROOT)
    codes = {row.get("code") for row in ledger.rows()}
    captures = [f"ordernote-{name}.png" for name in ("00", "01", "02")
                if (RENDERS / f"ordernote-{name}.png").is_file()]
    if "handoff-ordering-note" not in codes:
        ledger.record("act", code="handoff-ordering-note", authority="non-authoritative",
                      target="civilian-restore session on the Debian desktop",
                      note=NOTE, note_digest=NOTE_DIGEST, steps=[step["call_id"] for step in STEPS],
                      captures=captures,
                      reason="the corrected brief was queued ahead of the superseded one, so the session "
                             "would read the wrong counts last")
    print(json.dumps({"note_digest": NOTE_DIGEST, "steps": len(STEPS), "captures": captures,
                      "head": ledger.chain()["head"], "ledger": ledger.chain()["state"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
