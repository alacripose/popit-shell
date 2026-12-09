"""The one owner of the handoff brief text, rendered from the inventory JSON it cites.

The brief is a message that lands in the running civilian-restore session, so its numbers are read from
`probes/freebuff-project-inventory.json` instead of being typed by hand. That is what went wrong the
first time: the brief said "16 thread rows, each backed by a walk capture", which the inventory does not
support (one row is a placeholder, two rows are backed by earlier `inv-` captures).

    python tools/handoff_brief.py            # print the brief and its digest
    python tools/handoff_brief.py --json     # write runlogs/driver/handoff-brief.json for the sender
"""
from __future__ import annotations

import json
import pathlib
import sys

from blake3 import blake3

ROOT = pathlib.Path(__file__).resolve().parents[1]
INVENTORY = ROOT.parent / "civilian-restore" / "probes" / "freebuff-project-inventory.json"
SHIPPED = ROOT.parent / "civilian-restore" / "runlogs" / "driver" / "handoff-brief.json"
PLACEHOLDER = "(further rows behind"

TEMPLATE = (
    "Corrected handoff from the Windows-side coordinator to this civilian-restore session in Code mode. "
    "This supersedes the earlier queued handoff card, whose counts were wrong: it said 16 thread rows each "
    "backed by a walk capture. True state, from probes/freebuff-project-inventory.json digest {digest}: "
    "{projects} projects, {threads} transcribed thread rows, plus {placeholders} row that is only a "
    "placeholder for deadlock-model-forge's Show more region; {walk} rows are backed by walk captures and "
    "{inv} by the earlier inv captures. Open refusals there: {refusals}. Proven through the driver: "
    "input.wheel scrolls the sidebar, pointer button 3 opens the thread menu (Pin, Rename, Mark unread, "
    "Fork chat, Side chat, Archive, Share), window.focus reports observed activation. Next acts in this "
    "window: open db-mc-indev's row menu and render its archived row (its tooltip reads 1 chat, 1 "
    "archived), unarchive that thread through the UI with a capture before and after, expand "
    "deadlock-model-forge's Show more, then rerun python probes/freebuff_project_inventory.py and the "
    "family cascade refresh, agents, check, stage, check. The VNC viewer is observation only and never "
    "carries an act."
)


def render(inventory: dict | None = None) -> str:
    row = inventory if inventory is not None else json.loads(INVENTORY.read_text(encoding="utf-8"))
    threads = [thread for project in row["projects"] for thread in project.get("threads") or []]
    placeholders = [thread for thread in threads if str(thread.get("title", "")).startswith(PLACEHOLDER)]
    real = [thread for thread in threads if thread not in placeholders]
    walk = [thread for thread in real if "walk-" in str(thread.get("backed_by", ""))]
    return TEMPLATE.format(
        digest=row["digest"],
        projects=len(row["projects"]),
        threads=len(real),
        placeholders=len(placeholders),
        walk=len(walk),
        inv=len(real) - len(walk),
        refusals=", ".join(refusal["code"] for refusal in row.get("refusals") or []),
    )


def main() -> int:
    brief = render()
    digest = "blake3:" + blake3(brief.encode("utf-8")).hexdigest()
    if "--json" in sys.argv:
        SHIPPED.parent.mkdir(parents=True, exist_ok=True)
        SHIPPED.write_text(json.dumps({"brief": brief, "digest": digest}, indent=2), encoding="utf-8")
        print(json.dumps({"shipped": str(SHIPPED), "digest": digest, "chars": len(brief)}, indent=2))
        return 0
    print(brief)
    print()
    print(digest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
