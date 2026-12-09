"""Record the Debian surface acts in the kit ledger.

The Freebuff Desktop launch, the clicks, the scroll and the sign-in link were performed on the
physical Debian machine's own display by the agent over its ssh path. They were not carried by an
Axis ticket, so they are recorded as `non-authoritative` rows and the collision
`gui-act-without-axis-ticket` is written once, next to them. Nothing here claims authority it does
not have: the rows are what happened, and the refusal names the gap.

    python tools/record_debian_drive.py F:/Documents/civilian-restore/probes/freebuff-debian-surface.json
"""
from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.cua_devkit.ledger import Ledger  # noqa: E402


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    probe = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
    ledger = Ledger(ROOT)
    recorded = []
    for act in probe.get("acts") or []:
        recorded.append(ledger.record("act", code="debian-surface:" + act["act"],
                                      authority="non-authoritative",
                                      target=act.get("target"), at=act.get("at"),
                                      result=act.get("result"),
                                      probe_digest=probe.get("digest")))
    recorded.append(ledger.record("collision", code="gui-act-without-axis-ticket",
                                  authority="non-authoritative",
                                  detail="the Debian surface acts were performed with xdotool over ssh "
                                         "while the Axis was not asked for a ticket; the acts are real "
                                         "and the gap is named here",
                                  probe_digest=probe.get("digest")))
    recorded.append(ledger.record("act", code="freebuff-desktop-launched",
                                  authority="non-authoritative",
                                  host=probe.get("host"), geometry=probe.get("geometry"),
                                  window=(probe.get("freebuff") or [{}])[-1],
                                  orchestrator=probe.get("orchestrator"),
                                  signin_link=probe.get("signin_link")))
    print(json.dumps({"rows": len(recorded), "head": ledger.chain()["head"],
                      "state": ledger.chain()["state"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
