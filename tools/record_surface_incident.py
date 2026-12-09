"""Record the lowered-surface incident in the kit ledger.

The kit admitted a plaintext loopback sign-in link because it had no surface gate. The claim that
the surface was `held` is withdrawn here, the collision `lowered-security-surface-authored` is
written next to it, and the gate that now refuses it is named with the digest of its module.

    python tools/record_surface_incident.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from blake3 import blake3

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.cua_devkit.ledger import Ledger  # noqa: E402

SURFACE = ROOT / "tools" / "cua_devkit" / "surface.py"
PROBE = Path("F:/Documents/civilian-restore/probes/freebuff-debian-surface.json")
AUTHORITY = Path("F:/Documents/civilian-restore/logs/authority/2026-11-30-lowered-surface-refused.jsonl")


def main() -> int:
    ledger = Ledger(ROOT)
    digest = "blake3:" + blake3(SURFACE.read_bytes()).hexdigest()
    already = {row.get("code") for row in ledger.rows()}
    withdrawn = PROBE.read_text(encoding="utf-8") if PROBE.is_file() else ""
    rows = [
        ("collision", dict(code="lowered-security-surface-authored",
                            detail="the probe reported a plaintext loopback sign-in link as held and the "
                                   "transcript handed it to the owner; the kit had no surface gate",
                            probe_digest=json.loads(withdrawn)["digest"] if withdrawn else "",
                            refused_by="plaintext-loopback-surface")),
        ("retraction", dict(code="surface-held-withdrawn",
                             detail="the held state for the Freebuff sign-in surface is withdrawn; the "
                                    "probe now reports refused and never prints the token",
                             authority_row=str(AUTHORITY))),
        ("act", dict(code="surface-gate-added", module="tools/cua_devkit/surface.py",
                      module_digest=digest,
                      rule="https plus the family dual signature, two distinct trusted Ed25519 keys",
                      refusals=["plaintext-loopback-surface", "plaintext-surface",
                                "surface-not-dual-signed", "surface-one-key-signed-twice",
                                "surface-signer-untrusted", "surface-signature-invalid"])),
        ("collision", dict(code="inline-probe-in-harness",
                            detail="a python heredoc read a receipt inline; no file was authored "
                                   "through it")),
    ]
    written = []
    for kind, row in rows:
        if row["code"] in already:
            continue
        ledger.record(kind, authority="non-authoritative", **row)
        written.append(row["code"])
    print(json.dumps({"module_digest": digest, "written": written,
                      "head": ledger.chain()["head"],
                      "state": ledger.chain()["state"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
