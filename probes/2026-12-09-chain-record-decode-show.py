"""Probe: show the raw text of the record fields a long-base64 shape matched.

Run: python probes/2026-12-09-chain-record-decode-show.py [path-to.chain]

The decode probe reports a count; this one prints the field text around each match so the
reader can see what the shape actually is. It is kept because a count is not a reading.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import secrets_gate  # noqa: E402 - the same frame walk the gate uses

DEFAULT = Path("C:/Users/ala/Documents/shploingus-clean/chains/workspace.chain")
LONG = re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}\b")


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else DEFAULT
    shown = 0
    for frame, name, body in secrets_gate.record_fields(path.read_bytes()):
        if name == "previous":
            continue
        text = body.decode("utf-8", "replace")
        for match in LONG.finditer(text):
            value = match.group(0)
            start = max(0, match.start() - 40)
            print(f"frame {frame} field {name} len {len(value)}: …{text[start:match.end() + 20]}…")
            shown += 1
            if shown >= 8:
                print(f"{shown} shown")
                return 0
    print(f"{shown} shown")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
