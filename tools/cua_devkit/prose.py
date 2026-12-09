from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

SHELL = Path(__file__).resolve().parents[2]
FAMILY = SHELL.parent
GATE = FAMILY / "prose-fundamentals" / "tools" / "family_prose_gate.py"
SCHEMA = "popit.cua-devkit-prose/1"


def _module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _scanner():
    """The merged gate of record, not a deprecated per-project rule set."""
    if GATE.exists():
        return _module(GATE, "family_prose_gate")
    return None


def refuse(paths: list[Path]) -> list[dict]:
    module = _scanner()
    if module is None:
        return [{"file": "", "line": 0, "rule": "prose-checker-absent", "text": ""}]
    hits, _ = module.scan(paths)
    return hits


def check(texts: list[str], sweep: dict | None = None) -> dict:
    problems: list[str] = []
    joined = "\n".join(texts)
    if sweep:
        digest = str(sweep.get("digest") or "")
        row = str(sweep.get("row") or "")
        if digest and digest not in joined:
            problems.append(f"sweep-unverified-claim: {digest} is not on the page")
        if row and row not in joined:
            problems.append(f"sweep-unverified-claim: row {row} is not on the page")
    module = _scanner()
    if module is None:
        problems.append("prose-checker-absent: the fundamentals gate is not on disk")
    else:
        with tempfile.TemporaryDirectory() as folder:
            folder_ui = Path(folder) / "ui"
            folder_ui.mkdir(exist_ok=True)
            planted = folder_ui / "landing.py"
            planted.write_text("".join(f"hint(layout, {text!r})\n" for text in texts),
                               encoding="utf-8")
            hits, seen = module.scan([planted])
        if seen == 0:
            problems.append("prose-checker-empty: no string was read")
        for hit in hits[:20]:
            problems.append(f"{hit['rule']}: {hit['text'][:60]}")
    body = {"schema": SCHEMA, "visible": len(texts), "problems": problems[:24],
            "seal": hashlib.sha256(joined.encode("utf-8")).hexdigest(),
            "state": "held" if not problems else "refused"}
    return body
