from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import pathlib
import shutil
from pathlib import Path

# The gate of record lives in one checkout. The kit finds it from its own layout, and an
# environment variable wins when a build machine keeps it somewhere else. The old code
# used one arithmetic step and landed on F:\prose-fundamentals, one level short.
HERE = Path(__file__).resolve()
GATE_CANDIDATES = (
    Path(os.environ["PROSE_FUNDAMENTALS_GATE"]) if os.environ.get("PROSE_FUNDAMENTALS_GATE") else None,
    HERE.parents[2] / "prose-fundamentals" / "tools" / "family_prose_gate.py",
    HERE.parents[3] / "prose-fundamentals" / "tools" / "family_prose_gate.py",
    HERE.parents[1] / "prose-fundamentals" / "tools" / "family_prose_gate.py",
)
GATE = next((path for path in GATE_CANDIDATES if path is not None and path.is_file()),
            GATE_CANDIDATES[1])
SCHEMA = "popit.cua-devkit-prose/2"
CHECK_DIR = HERE.parent / ".prose-check"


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


def rules() -> list[dict]:
    """The rule set, read from the registry beside the gate."""
    path = GATE.parents[1] / "fundamentals.json"
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return [{"id": rule.get("id"), "statement": rule.get("statement"),
             "refusal": rule.get("loud_refusal")} for rule in data.get("rules", [])]


def refuse(paths: list[Path]) -> list[dict]:
    module = _scanner()
    if module is None:
        return [{"file": "", "line": 0, "rule": "prose-checker-absent", "text": ""}]
    hits, _ = module.scan(paths)
    return hits


def check(texts: list[str], sweep: dict | None = None) -> dict:
    if isinstance(texts, str):
        texts = [texts]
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
        # A document, not a UI label. The old plant was a `.py`, and the gate of record
        # does not read a `.py` as prose, so the check read 0 strings and refused
        # everything. A `.md` is the surface a document actually is.
        CHECK_DIR.mkdir(parents=True, exist_ok=True)
        planted = CHECK_DIR / "landing.md"
        planted.write_text("\n\n".join(text for text in texts if text.strip()) + "\n",
                           encoding="utf-8")
        try:
            hits, seen = module.scan([planted])
        finally:
            shutil.rmtree(CHECK_DIR, ignore_errors=True)
        if seen == 0:
            problems.append("prose-checker-empty: no string was read")
        for hit in hits[:20]:
            problems.append(f"{hit['rule']}: {hit['text'][:60]}")
    body = {"schema": SCHEMA, "visible": len(texts), "problems": problems[:24],
            "seal": hashlib.sha256(joined.encode("utf-8")).hexdigest(),
            "state": "held" if not problems else "refused"}
    return body
