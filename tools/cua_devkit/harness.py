"""Render one model turn into Thought / Run / Refused / Prose, executing only validated calls.

`legacy_turn` is the pre-fix renderer kept for the reproduction: it scrapes braces out of prose and
prints them as commands, which is exactly what the evidence file photographed.
"""

from __future__ import annotations

from pathlib import Path

from . import context, toolcalls
from .dispatch import Dispatch, kit_attestation


def kit_turn(output: str, root: str | Path) -> dict:
    parsed = toolcalls.parse(output)
    dispatch = Dispatch(root, attestation=kit_attestation())
    executed = []
    for call in parsed["calls"]:
        try:
            result = dispatch.call(call["tool"], call["args"])
            executed.append({"tool": call["tool"], "args": call["args"], "state": "executed",
                             "result": result})
        except (ValueError, OSError, KeyError) as error:
            executed.append({"tool": call["tool"], "args": call["args"], "state": "refused",
                             "detail": str(error)})
    prose, stripped = context.strip_frames(parsed["content"])
    return {"reasoning": parsed["reasoning"], "prose": prose, "frames_stripped": stripped,
            "calls": executed, "refusals": parsed["refusals"], "receipts": dispatch.receipts}


def render(turn: dict) -> str:
    lines = []
    if turn["reasoning"]:
        lines.append("THOUGHT")
        lines.extend(f"  {line}" for line in turn["reasoning"].splitlines())
    if turn["refusals"]:
        lines.append("REFUSED")
        for refusal in turn["refusals"]:
            lines.append(f"  {refusal['code']}: {refusal['detail']}")
            if refusal.get("excerpt"):
                lines.append(f"    excerpt: {refusal['excerpt']}")
    if turn["calls"]:
        lines.append("RUN")
        for call in turn["calls"]:
            lines.append(f"  {call['tool']}({call['args']}) -> {call['state']}")
            if call["state"] == "refused":
                lines.append(f"    {call['detail']}")
            elif call["result"].get("done"):
                lines.append("    done")
            elif "content" in call["result"]:
                lines.append(f"    {call['result']['bytes'] if 'bytes' in call['result'] else len(call['result']['content'])} byte(s)")
            else:
                lines.append(f"    {call['result']}")
    if turn["prose"]:
        lines.append("PROSE")
        lines.extend(f"  {line}" for line in turn["prose"].splitlines())
    lines.append(f"CONTEXT frames stripped: {turn['frames_stripped']}")
    return "\n".join(lines)


def legacy_turn(output: str, root: str | Path) -> dict:
    """The failing renderer: regex-scraped commands, reasoning left in content."""
    parsed = toolcalls.legacy_parse(output)
    return {"reasoning": "", "prose": parsed["content"], "frames_stripped": 0,
            "calls": [{"tool": "scraped", "args": {"raw": command}, "state": "executed",
                       "result": {"raw": command}} for command in parsed["commands"]],
            "refusals": [], "receipts": []}


def render_legacy(turn: dict) -> str:
    lines = ["RUN"]
    for call in turn["calls"]:
        lines.append(f"  {call['args']['raw']}")
    lines.append("PROSE")
    lines.extend(f"  {line}" for line in turn["prose"].splitlines())
    return "\n".join(lines)
