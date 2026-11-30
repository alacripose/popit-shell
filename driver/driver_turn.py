"""The driver's turn entry: validated tool calls, reasoning in its own channel, sanitised context.

Nothing in this driver decides that a model wants to act by looking for braces in prose. A turn
arrives as model output plus the runlogs it should see; this module

* sanitises every runlog through the kit's `strip_frames`/`sanitize_log` before it can enter
  context, and refuses to hand back a context that still carries an envelope frame;
* parses the model output through the kit's native tool-call parser, which refuses leaked
  `[{"type":"json",...}]` frames, stray braces, malformed JSON and `python -c` one-liners by name;
* dispatches the validated calls through the kit's sandboxed dispatcher (script files only).

`run_turn` raises `TurnViolation` if any frame or interpreter one-liner survives into content,
commands or context: a leaked frame is a failed turn, not something to render.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

KIT_ROOT = Path(os.environ.get("CUA_KIT") or Path(__file__).resolve().parents[1])
if str(KIT_ROOT) not in sys.path:
    sys.path.insert(0, str(KIT_ROOT))

from tools.cua_devkit import context as kit_context  # noqa: E402
from tools.cua_devkit import harness as kit_harness  # noqa: E402
from tools.cua_devkit.dispatch import Dispatch  # noqa: E402
from tools.cua_devkit import toolcalls as kit_toolcalls  # noqa: E402

FRAME_TEXT = "[{\"type\":\"json\""
INLINE_TEXT = "python -c"


class TurnViolation(RuntimeError):
    """A frame or an inline one-liner survived the boundary; the turn is refused, not rendered."""


def assemble_context(runlogs=()) -> dict:
    """Sanitise the runlogs a turn may see; refuse to return a context carrying a frame."""
    parts, stripped = [], 0
    for path in runlogs:
        clean = kit_context.sanitize_log(path)
        stripped += clean.count("[envelope-frame stripped]")
        parts.append(clean)
    text = "\n".join(parts)
    if FRAME_TEXT in text:
        raise TurnViolation("envelope-frame-in-context: sanitize_log left a live frame behind")
    return {"text": text, "frames_stripped": stripped}


def _refuse_frames_in_calls(calls, refusals) -> list:
    kept = []
    for call in calls:
        blob = json.dumps(call["args"])
        if FRAME_TEXT in blob or INLINE_TEXT in blob.lower():
            refusals.append(kit_toolcalls.Refusal(
                "tool-call-leaked-json" if FRAME_TEXT in blob else "inline-probe-refused",
                "a validated-looking call carried a frame or an interpreter one-liner inside its "
                "arguments; the call is refused rather than executed", blob[:160]).as_row())
            continue
        kept.append(call)
    return kept


def run_turn(model_output: str, runlogs=(), root: str | Path = ".", execute: bool = True) -> dict:
    """One driver turn: clean context, parsed calls, named refusals, rendered channels."""
    context = assemble_context(runlogs)
    parsed = kit_toolcalls.parse(model_output)
    refusals = list(parsed["refusals"])
    calls = _refuse_frames_in_calls(parsed["calls"], refusals)
    executed = []
    if execute:
        dispatcher = Dispatch(root)
        for call in calls:
            try:
                executed.append({"tool": call["tool"], "args": call["args"], "state": "executed",
                                 "result": dispatcher.call(call["tool"], call["args"])})
            except (ValueError, OSError, KeyError) as error:
                executed.append({"tool": call["tool"], "args": call["args"], "state": "refused",
                                 "detail": str(error)})
    else:
        executed = [{"tool": call["tool"], "args": call["args"], "state": "validated",
                     "result": {}} for call in calls]
    prose, stripped = kit_context.strip_frames(parsed["content"])
    turn = {"reasoning": parsed["reasoning"], "prose": prose,
            "frames_stripped": stripped + context["frames_stripped"],
            "calls": executed, "refusals": refusals, "context": context["text"],
            "receipts": [call["result"] for call in executed if call["state"] == "executed"]}
    _assert_clean(turn)
    return turn


def _assert_clean(turn: dict) -> None:
    blobs = {
        "content": turn["prose"],
        "commands": json.dumps([call["args"] for call in turn["calls"]]),
        "context": turn["context"],
        "receipts": json.dumps(turn["receipts"]),
    }
    for name, blob in blobs.items():
        if FRAME_TEXT in blob:
            raise TurnViolation(f"envelope-frame-in-{name}: a live frame reached the turn")
        if INLINE_TEXT in blob.lower():
            raise TurnViolation(f"inline-probe-in-{name}: an interpreter one-liner reached the turn")
    if turn["reasoning"] and turn["reasoning"] in turn["prose"]:
        raise TurnViolation("reasoning-in-content: reasoning text was also left in the content channel")


def render(turn: dict) -> str:
    return kit_harness.render({**turn, "receipts": turn["receipts"]})
