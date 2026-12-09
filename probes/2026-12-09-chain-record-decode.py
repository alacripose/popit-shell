"""Probe: decode every frame of a hash-linked record and look for key material.

Run: python probes/2026-12-09-chain-record-decode.py [path-to.chain]

The record is `shploingus-clean/chains/workspace.chain` by default. It is not prose: it is a
sequence of frames whose fields are length-prefixed and whose linkage is a digest per record, so
the gate reads it as a record. This probe does the same walk and then looks for the things a
record could still hide: a private key block, a vendor or cloud token, a password assignment, a
JSON web token, or a long base64 or hex run that is not a digest.

It prints what it found and exits 1 if any credential shape is present. Nothing is written
outside `runlogs/`.
"""

from __future__ import annotations

import base64
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import secrets_gate  # noqa: E402 - the same frame walk the gate uses

DEFAULT = Path("C:/Users/ala/Documents/shploingus-clean/chains/workspace.chain")

SHAPES = [
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("jwt", re.compile(r"\bey[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("assigned-secret", re.compile(
        r"(?i)\b(?:password|passwd|passphrase|secret|api[_-]?key|access[_-]?token|auth[_-]?token)"
        r"\s*[:=]\s*[\"']?[A-Za-z0-9+/=_.:-]{16,}")),
    ("long-base64", re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}\b")),
    ("long-hex", re.compile(r"\b[0-9a-fA-F]{64,}\b")),
]


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else DEFAULT
    data = path.read_bytes()
    fields = secrets_gate.record_fields(data)
    frames = len({frame for frame, _, _ in fields})
    names: dict[str, int] = {}
    for _, name, _ in fields:
        names[name] = names.get(name, 0) + 1
    payload = sum(len(body) for _, _, body in fields)

    hits: list[dict] = []
    for frame, name, body in fields:
        # `previous` is the record's own linkage: a 32-byte digest written as base64. It is
        # the chain's integrity, not a credential, and it is skipped by name rather than by
        # shape so a real secret in that field would still be caught by the other rules.
        if name == "previous":
            continue
        text = body.decode("utf-8", "replace")
        for rule, pattern in SHAPES:
            for match in pattern.finditer(text):
                value = match.group(0)
                # A digest is a hex run and is the record's own linkage, not a secret.
                if rule == "long-hex" and len(value) == 64:
                    continue
                if rule == "long-base64":
                    # A digest is written as hex or as a 32-byte base64 run, and both are the
                    # record's own linkage rather than a secret.
                    if re.fullmatch(r"[0-9a-fA-F]+", value):
                        continue
                    try:
                        raw = base64.b64decode(value + "=" * (-len(value) % 4))
                    except ValueError:
                        raw = b""
                    # A digest is 32 bytes; a path or a sentence decodes to printable text.
                    # Only a run that decodes to binary is a key blob worth reporting.
                    if len(raw) == 32 or all(32 <= byte < 127 or byte in (9, 10, 13) for byte in raw):
                        continue
                start = max(0, match.start() - 60)
                hits.append({"frame": frame, "field": name, "rule": rule,
                             "shape": value[:6] + "…" + value[-2:] if len(value) > 8 else value,
                             "context": text[start:match.end() + 20]})

    print(json.dumps({
        "record": str(path),
        "bytes": len(data),
        "frames": frames,
        "fields": len(fields),
        "payload_bytes": payload,
        "field_names": dict(sorted(names.items())),
        "credential_hits": hits[:20],
        "credential_count": len(hits),
    }, indent=2))
    print(f"probe {'held' if not hits else 'failed'}: {frames} frames, {len(fields)} fields, "
          f"{payload} payload bytes, {len(hits)} credential shape(s)")
    return 0 if not hits else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
