"""Record the handoff messages delivered into the civilian-restore session's own composer.

Two deliveries happened, and the record keeps both honestly:

1. The first brief, which said "16 thread rows, each backed by a walk capture". That was wrong — the
   inventory has 15 transcribed rows plus one placeholder, and two rows are backed by earlier `inv-`
   captures — so it is recorded as `handoff-brief-superseded` and a correction was sent after it.
2. The corrected brief, rendered by `tools/handoff_brief.py` from the inventory JSON, recorded as
   `handoff-message-queued` with the brief's own digest.

The steps come from the sender's own call ids. `send-handoff-focus` is recorded with the code the driver
gave it (`display-adapter-refused` when the recorded window id was stale), never a synthetic one.

    python tools/record_handoff_message.py
"""
from __future__ import annotations

import datetime
import json
import sys
from pathlib import Path

from blake3 import blake3

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import handoff_brief  # noqa: E402
from tools.cua_devkit.ledger import Ledger  # noqa: E402

OUT = ROOT / "artifacts" / "handoffs" / "2026-11-30-debian-freebuff-message.json"
RENDERS = Path("F:/Documents/civilian-restore/artifacts/renders")

FIRST = {
    "tag": "send-handoff",
    "brief": (
        "Handoff from the Windows-side coordinator to this civilian-restore session in Code mode. State "
        "carried by driver receipts: input.wheel and a button on input.pointer are live; window.focus is "
        "verified with observed activation; the project inventory now covers all 11 projects and 16 thread "
        "rows, each backed by a walk capture call id (walk-01..walk-19). Remaining refusals, all recorded "
        "in probes/freebuff-project-inventory.json (digest blake3:8aae0e80c485): archived-rows-unreached, "
        "because db-mc-indev's row tooltip reads 1 chat, 1 archived and no archived row has been rendered; "
        "show-more-unexpanded on deadlock-model-forge; thread-draft-created; archive-state-partial. Next "
        "acts in this window: open db-mc-indev's row menu to render its archived row, unarchive it through "
        "the UI, capture before and after, expand deadlock-model-forge's Show more, then rerun python "
        "probes/freebuff_project_inventory.py and the family cascade refresh, agents, check, stage, check. "
        "Do not use the VNC viewer as a driver; it is observation only."
    ),
    "steps": [
        {"call_id": "send-handoff-focus", "tool": "window.focus", "status": "refused",
         "code": "display-adapter-refused",
         "note": "the id recorded in the script (39845954) belonged to an earlier launch; the journal "
                 "carries display-adapter-refused for this call"},
        {"call_id": "send-handoff-cap-before", "tool": "screen.capture", "status": "ok", "task_id": "task-0120"},
        {"call_id": "send-handoff-click", "tool": "input.pointer", "status": "ok", "task_id": "task-0121"},
        {"call_id": "send-handoff-type", "tool": "input.type", "status": "ok", "task_id": "task-0122"},
        {"call_id": "send-handoff-cap-typed", "tool": "screen.capture", "status": "ok", "task_id": "task-0123"},
        {"call_id": "send-handoff-enter", "tool": "input.key", "status": "ok", "task_id": "task-0124"},
        {"call_id": "send-handoff-cap-sent", "tool": "screen.capture", "status": "ok", "task_id": "task-0125"},
    ],
    "defect": "said 16 thread rows each backed by a walk capture; the inventory has 15 transcribed rows "
              "plus one placeholder, and two rows are backed by inv- captures",
}


def digest_of(text: str) -> str:
    return "blake3:" + blake3(text.encode("utf-8")).hexdigest()


def main() -> int:
    captures = {}
    for path in sorted(RENDERS.glob("send-handoff-*.png")) + sorted(RENDERS.glob("correction-*.png")):
        captures[path.name] = {"bytes": path.stat().st_size,
                               "digest": "blake3:" + blake3(path.read_bytes()).hexdigest()}
    corrected = handoff_brief.render()
    payload = {
        "schema": "popit.debian-freebuff-handoff-message/2",
        "at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "target": "civilian-restore / 'Civilian Restore Popit-Shell Task', the project's running session "
                  "on the Debian desktop's Freebuff app in Code mode",
        "route": "POST /v1/tasks on 127.0.0.1:8765 -> call_body -> Policy.authorize -> host_display",
        "first": {**FIRST, "brief_digest": digest_of(FIRST["brief"]), "outcome": "queued under the "
                  "composer while the session was mid-turn"},
        "corrected": {"brief": corrected, "brief_digest": digest_of(corrected),
                      "rendered_from": "probes/freebuff-project-inventory.json"},
        "superseded": "the first brief's counts are wrong and the corrected brief supersedes it; both are "
                      "queued in the same session, in that order",
        "evidence_limits": [
            "the app shows the briefs as queued items; a delivered turn is not claimed until the app "
            "renders one as a message",
            "send-handoff-focus refused with display-adapter-refused after the app restarted; the "
            "pointer and key acts carry their own receipts",
        ],
        "captures": captures,
        "inventory": {"path": "civilian-restore/probes/freebuff-project-inventory.json"},
    }
    body = {key: value for key, value in payload.items() if key != "digest"}
    payload["digest"] = digest_of(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")

    ledger = Ledger(ROOT)
    codes = {row.get("code") for row in ledger.rows()}
    if "handoff-brief-superseded" not in codes:
        ledger.record("retraction", code="handoff-brief-superseded", authority="non-authoritative",
                      withdraws="handoff-message-queued",
                      reason=FIRST["defect"],
                      superseded_by_digest=payload["corrected"]["brief_digest"])
    if "handoff-message-corrected" not in codes:
        ledger.record("act", code="handoff-message-corrected", authority="non-authoritative",
                      target="civilian-restore session on the Debian desktop",
                      receipt_digest=payload["digest"],
                      brief_digest=payload["corrected"]["brief_digest"])
    inventory = json.loads((ROOT.parent / "civilian-restore" / "probes" /
                            "freebuff-project-inventory.json").read_text(encoding="utf-8"))
    if "handoff-message-digest-synced" not in codes:
        ledger.record("act", code="handoff-message-digest-synced", authority="non-authoritative",
                      inventory_digest=inventory["digest"],
                      inventory_message_digest=inventory["handoff"].get("message_digest"),
                      receipt_digest=payload["digest"])
    print(json.dumps({"receipt": str(OUT), "digest": payload["digest"],
                      "first_brief": payload["first"]["brief_digest"],
                      "corrected_brief": payload["corrected"]["brief_digest"],
                      "captures": list(captures),
                      "head": ledger.chain()["head"], "ledger": ledger.chain()["state"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
