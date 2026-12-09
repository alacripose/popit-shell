"""Record the sidebar inventory pass in the kit ledger.

    python tools/record_inventory_pass.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.cua_devkit.ledger import Ledger  # noqa: E402

PROBE = Path("F:/Documents/civilian-restore/probes/freebuff-project-inventory.json")
AUTHORITY = "F:/Documents/civilian-restore/logs/authority/2026-11-30-viewer-is-not-a-driver.jsonl"


def main() -> int:
    ledger = Ledger(ROOT)
    already = {row.get("code") for row in ledger.rows()}
    probe = json.loads(PROBE.read_text(encoding="utf-8")) if PROBE.is_file() else {}
    rows = [
        ("act", dict(code="freebuff-inventory-pass",
                     projects=probe.get("projects_total"),
                     projects_observed=probe.get("projects_observed"),
                     threads=probe.get("reconciliation", {}).get("threads_observed"),
                     focus_window="39845937", focus_verified=True,
                     probe_digest=probe.get("digest"), state=probe.get("state"))),
        ("collision", dict(code="inventory-incomplete-sidebar-unwalkable",
                           detail="the driver registry's input.pointer takes {x,y} only: a left click, "
                                  "no wheel, no button. The project list is longer than the display, so "
                                  "8 of 11 projects and any archived view stayed unobserved. The kit "
                                  "refuses to name them from the store and call that a UI observation.",
                           authority_row=AUTHORITY,
                           refusals=[row.get("code") for row in probe.get("refusals") or []])),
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
