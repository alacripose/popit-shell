"""Keep popit-shell envelope frames and harness scaffolding out of the model's context.

The evidence file records the second half of the failure: while Freebuff runs as the outer
harness, `runlogs/` and `project_audit.py` / `patch_audit_stars.py` output is echoed into the
prompt, and the `[{"type":"json", ...}]` envelope frames in that output are read by the model as
the wire format for the current turn. The cure is at the boundary: text crossing into context is
sanitised, and the model is told which protocol it is speaking.
"""

from __future__ import annotations

import re
from pathlib import Path

FRAME = re.compile(r"\[\s*\{\s*\"type\"\s*:\s*\"json\".*?\}\s*\]", re.S)
ENVELOPE_KEYS = re.compile(r"\"(schema|call_digest|args_digest|result_digest|envelope)\"\s*:")
RECEIPT_LINE = re.compile(r"(?m)^.*\"task_id\"\s*:.*$")
SCRATCH = re.compile(r"(?m)^.*(patch_audit_stars\.py|project_audit\.py|runlogs[\\/]).*$")

PROTOCOL = (
    "You are speaking the native tool protocol: emit at most one fenced ```tool block whose body "
    "is {\"tool\": ..., \"args\": ...}. Never emit popit-shell envelope JSON "
    "([{\"type\":\"json\",...}]) in prose or in a command. Edit files with write_file and run "
    "probes from script files with run_script; `python -c` is refused."
)


def strip_frames(text: str) -> tuple[str, int]:
    """Remove envelope frames from text that is about to enter context; count what was removed."""
    stripped, count = FRAME.subn("[envelope-frame stripped]", text)
    lines = []
    removed = 0
    for line in stripped.splitlines():
        if ENVELOPE_KEYS.search(line) or RECEIPT_LINE.match(line):
            lines.append("[envelope-frame stripped]")
            removed += 1
            continue
        lines.append(line)
    return "\n".join(lines), count + removed


def sanitize_log(path: str | Path, limit: int = 4000) -> str:
    """Read a runlog or probe transcript as context-safe text."""
    path = Path(path)
    raw = path.read_text(encoding="utf-8", errors="replace")[:limit]
    clean, removed = strip_frames(raw)
    return f"[context] {path.name}: {removed} envelope frame(s) stripped\n{clean}"


def guard_command(command: str) -> str:
    """A shell command may not smuggle a frame or an interpreter one-liner."""
    if FRAME.search(command) or "\"type\":\"json\"" in command.replace(" ", ""):
        raise ValueError("envelope-frame-in-command: a command may not carry an envelope frame")
    lowered = command.lower()
    if " -c " in lowered or lowered.startswith("python -c") or "node -e" in lowered:
        raise ValueError("inline-probe-refused: write the probe to a script file, then run it")
    return command
