"""Probe: the two new gate legs refuse a fabricated bad case and pass a good one.

Run: python probes/2026-12-09-temp-and-reword-checks.py

The probe builds four scratch trees under `runlogs/probes/hygiene/` (a family path, and
`runlogs/` is ignored by the repository), commits one file in each, and calls the gate's own
functions against them. Nothing here writes to C: or to a system temp directory, and the
scratch trees are left in place as the evidence of what was measured.

  no-c-drive-or-temp-path  bad: a commit adding `AppData/Local/Temp/scratch.log`
                           good: a commit adding `docs/note.md`
  reword-needs-cua-run     bad: `docs/claim.md` says "reworded" with no driver journal
                           good: the same claim with a signed `fs.write` at the file's mtime
"""

from __future__ import annotations

import datetime
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import gate  # noqa: E402 - the gate under test

SCRATCH = ROOT / "runlogs" / "probes" / "hygiene"


def git(tree: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(tree), "-c", "user.email=probe@family", "-c", "user.name=probe", *args],
        check=True, capture_output=True, text=True, timeout=120,
    )


def force_remove(func, path, _error) -> None:
    """A git object is read-only on Windows; clear the bit and retry the unlink."""
    os.chmod(path, 0o700)
    func(path)


def tree(name: str, files: dict[str, str]) -> Path:
    path = SCRATCH / name
    if path.exists():
        shutil.rmtree(path, onexc=force_remove)
    path.mkdir(parents=True)
    git(path, "init", "-q")
    for rel, body in files.items():
        target = path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "probe")
    return path


def run(leg, root: Path) -> tuple[bool, str]:
    """Call one leg and say whether it refused, with the line it printed."""
    gate.REFUSALS.clear()
    gate.CHECKS.clear()
    leg(root)
    refused = list(gate.REFUSALS)
    return bool(refused), (refused[0] if refused else (gate.CHECKS[0] if gate.CHECKS else ""))


def main() -> int:
    SCRATCH.mkdir(parents=True, exist_ok=True)
    failures = 0

    bad = tree("temp-bad", {"AppData/Local/Temp/scratch.log": "a scratch file\n"})
    refused, line = run(gate.path_hygiene_refusals, bad)
    print(f"{'ok  ' if refused else 'FAIL'} temp-bad refused: {line}")
    failures += 0 if refused else 1

    good = tree("temp-good", {"docs/note.md": "A note.\n"})
    refused, line = run(gate.path_hygiene_refusals, good)
    print(f"{'FAIL' if refused else 'ok  '} temp-good passed: {line}")
    failures += 1 if refused else 0

    claim = "The paragraph was reworded for the budget.\n"
    reword_bad = tree("reword-bad", {"docs/claim.md": claim})
    refused, line = run(gate.reword_claim_refusals, reword_bad)
    print(f"{'ok  ' if refused else 'FAIL'} reword-bad refused: {line}")
    failures += 0 if refused else 1

    reword_good = tree("reword-good", {"docs/claim.md": claim})
    target = reword_good / "docs" / "claim.md"
    at = datetime.datetime.fromtimestamp(
        target.stat().st_mtime, datetime.timezone.utc).isoformat(timespec="seconds")
    journal = reword_good / "runlogs" / "driver" / "journal.jsonl"
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.write_text(json.dumps({
        "tool": "fs.write", "status": "ok", "at": at,
        "paths": [str(target)], "ticket": "probe",
    }) + "\n", encoding="utf-8")
    refused, line = run(gate.reword_claim_refusals, reword_good)
    print(f"{'FAIL' if refused else 'ok  '} reword-good passed: {line}")
    failures += 1 if refused else 0

    print(f"probe {'held' if failures == 0 else f'failed ({failures})'}; scratch kept at "
          f"{SCRATCH.relative_to(ROOT)}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
