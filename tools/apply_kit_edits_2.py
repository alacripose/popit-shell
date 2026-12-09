"""Second wiring pass: the publisher key lives in the settings package root; the ledger must dedupe."""
from __future__ import annotations

import pathlib

HERE = pathlib.Path(__file__).resolve().parent


def patch(path: pathlib.Path, edits: list[tuple[str, str]]) -> None:
    text = path.read_text(encoding="utf-8")
    for anchor, replacement in edits:
        if anchor not in text:
            if replacement in text:
                print(f"{path.name}: already applied")
                continue
            raise SystemExit(f"anchor-absent in {path.name}: {anchor[:60]!r}")
        text = text.replace(anchor, replacement, 1)
    path.write_text(text, encoding="utf-8")
    print(f"{path.name}: patched")


patch(HERE / "popit_package_facts.py", [
    ("SIGNERS = ((\"Popit settings publisher\", ROOT / \"settings.key\"),\n"
     "           (\"Owner desk\", ROOT / \"runlogs\" / \"toast\" / \"desk.key\"))",
     "SIGNERS = ((\"Popit settings publisher\", ROOT / \"runlogs\" / \"toast\" / \"settings\" / \"settings.key\"),\n"
     "           (\"Owner desk\", ROOT / \"runlogs\" / \"toast\" / \"desk.key\"))"),
])
patch(HERE / "cua_devkit" / "ledger.py", [
    ("            try:\n                written.append(self.record(\"family\", **row))\n"
     "            except ValueError:\n                continue",
     "            try:\n                written.append(self.record(\"family\", **row))\n"
     "            except ValueError:\n                continue\n            seen.add(key)"),
])
