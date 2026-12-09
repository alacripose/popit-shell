"""Fifth wiring pass: autology globs the kit's own modules; the turn passes no undeclared arg."""
from __future__ import annotations

import pathlib

HERE = pathlib.Path(__file__).resolve().parent


def patch(path: pathlib.Path, edits: list[tuple[str, str]]) -> None:
    text = path.read_text(encoding="utf-8")
    for anchor, replacement in edits:
        if anchor in text:
            text = text.replace(anchor, replacement, 1)
        elif replacement in text:
            print(f"{path.name}: already applied")
        else:
            raise SystemExit(f"anchor-absent in {path.name}: {anchor[:70]!r}")
    path.write_text(text, encoding="utf-8")
    print(f"{path.name}: patched")


patch(HERE / "cua_devkit" / "ledger.py", [
    ("        acted = acted or [\"ledger\", \"debian\", \"dispatch\", \"toolcalls\", \"reproduce\"]",
     "        if acted is None:\n"
     "            acted = sorted(path.stem for path in (self.root / \"tools\" / \"cua_devkit\").glob(\"*.py\"))"),
])

patch(HERE / "run_popit_issue_codemode.py", [
    (" {\"tool\": \"kit_autology\", \"args\": {\"units\": [\"ledger\", \"debian\", \"dispatch\", \"toolcalls\", \"reproduce\", \"harness\"]}},",
     " {\"tool\": \"kit_autology\", \"args\": {}},"),
])
