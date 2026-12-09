"""Native, schema-checked tool calls, and named refusals for the ways text leaks them.

The failure this module exists for is written down in
`docs/family evidence/The screenshot shows an AI coding agent interface where unparsed tool….md`:
a harness scraped tool invocations out of free text with a regex, so a raw
`[{"type":"json","value":{...}}]` frame and the stray `}` after it were rendered as Thought/Run
prose instead of executing, and reasoning text bled into command strings.

Two rules replace the scrape:

* A tool call is a fenced `tool` block whose body is one JSON object
  `{"tool": <name>, "args": {...}}` (or an array of them). Anything else is prose.
* A fragment that *looks* like a leaked call - a `{"type": "json"}` frame, a bare closing brace
  from such a frame - is refused by name with a diagnostic, never executed and never printed
  as if it were a command.

`parse()` is the only way a harness should learn that the model wants to act.
"""

from __future__ import annotations

import json
import re

TOOL_BLOCK = re.compile(r"```tool[ \t]*\r?\n(.*?)```", re.S)
THINK_BLOCK = re.compile(r"<(thought|thinking|reasoning)>(.*?)</\1>", re.S | re.I)
LEAK_FRAME = re.compile(r"\[\s*\{\s*\"type\"\s*:\s*\"json\".*?\}\s*\]", re.S)
LEAK_MARKER = re.compile(r"\"type\"\s*:\s*\"json\"")
STRAY_BRACE = re.compile(r"(?m)^\s*\}\s*$")
INLINE_PROBE = re.compile(r"(?i)\b(python[23]?|py)\s+-c\b|bash\s+-c\b|sh\s+-c\b|node\s+-e\b")
BULK_REPLACE = re.compile(r"\.replace\(\s*(['\"]).{20,}?\1", re.S)

TOOLS = {
    "read_file": {"required": {"path": str}},
    "write_file": {"required": {"path": str, "content": str}},
    "list_dir": {"required": {"path": str}},
    "search": {"required": {"pattern": str}},
    "run_script": {"required": {"path": str}},
    "debian_probe": {"required": {}},
    "debian_transport": {"required": {}},
    "debian_run": {"required": {"command": str}},
    "family_bring_forward": {"required": {}},
    "ledger_record": {"required": {"kind": str}},
    "ledger_chain": {"required": {}},
    "civilian_learn": {"required": {"store": str}},
    "kit_autology": {"required": {}},
    "surface_admit": {"required": {"url": str}},
    "surface_admit_dual": {"required": {"url": str, "signers": str}},
    "landing_publish": {"required": {"name": str, "ticket": str}},
    "store_refresh": {"required": {"ticket": str}},
    "done": {"required": {}},
}
FORBIDDEN_ARGS = ("python -c", "bash -c", "sh -c", "node -e")


class Refusal(Exception):
    """A named refusal: `code` is stable, `detail` names the fix."""

    def __init__(self, code: str, detail: str, excerpt: str = ""):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.excerpt = excerpt

    def as_row(self) -> dict:
        return {"code": self.code, "detail": self.detail,
                "excerpt": self.excerpt[:160]}


def split_reasoning(text: str) -> tuple[str, str]:
    """Reasoning leaves content: it is kept in its own channel and never reaches a command."""
    reasoning = []

    def take(match):
        reasoning.append(match.group(2).strip())
        return "\n"

    content = THINK_BLOCK.sub(take, text)
    return "\n".join(reasoning).strip(), content


def scan_leaks(content: str) -> list[dict]:
    """Find leaked tool-call text and remove it from anything a human will read."""
    refusals = []
    for match in LEAK_FRAME.finditer(content):
        refusals.append(Refusal(
            "tool-call-leaked-json",
            "a `{\"type\":\"json\"}` frame reached the text channel; emit a fenced ```tool JSON "
            "call through the native channel instead",
            match.group(0)).as_row())
    content = LEAK_FRAME.sub("[leaked tool-call frame removed]", content)
    if LEAK_MARKER.search(content):
        line = next(line for line in content.splitlines() if LEAK_MARKER.search(line))
        refusals.append(Refusal(
            "tool-call-leaked-json",
            "a partial `{\"type\":\"json\"}` marker survived in prose; the frame is truncated, so "
            "re-emit the call as one complete ```tool block",
            line).as_row())
        content = "\n".join("[leaked tool-call frame removed]" if LEAK_MARKER.search(line) else line
                            for line in content.splitlines())
    if STRAY_BRACE.search(content):
        refusals.append(Refusal(
            "tool-call-stray-brace",
            "a bare `}` closed a frame that was never opened in the text channel; remove it and "
            "re-emit the call through the native channel", "}").as_row())
        content = STRAY_BRACE.sub("", content)
    return refusals, content


def _check_args(name: str, args: dict) -> None:
    spec = TOOLS[name]
    # An inline interpreter one-liner is refused by its own name before any shape error, so the
    # diagnostic names the habit rather than an extra key it happened to sit beside.
    for key, value in args.items():
        if isinstance(value, str) and any(token in value.lower() for token in FORBIDDEN_ARGS):
            raise Refusal(
                "inline-probe-refused",
                f"{name}.{key} carries an inline interpreter one-liner; write the probe to a script "
                "file and call run_script with its path")
        if isinstance(value, str) and BULK_REPLACE.search(value):
            raise Refusal(
                "inline-probe-refused",
                f"{name}.{key} carries a bulk `text.replace(` edit; run it from a script file so "
                "quoting cannot collide with the call payload")
    for key, kind in spec["required"].items():
        if key not in args:
            raise Refusal("tool-call-invalid", f"{name} is missing `{key}`")
        if not isinstance(args[key], kind):
            raise Refusal("tool-call-invalid", f"{name}.{key} must be {kind.__name__}")
    extra = set(args) - set(spec["required"])
    if extra:
        raise Refusal("tool-call-invalid", f"{name} does not accept {sorted(extra)}")


def parse(output: str) -> dict:
    """Return {'reasoning', 'content', 'calls', 'refusals'}; never executes anything."""
    reasoning, content = split_reasoning(output)
    refusals, content = scan_leaks(content)
    calls = []
    for block in TOOL_BLOCK.finditer(content):
        body = block.group(1).strip()
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as error:
            refusals.append(Refusal(
                "tool-call-malformed",
                f"the ```tool block is not valid JSON ({error.msg} at {error.colno}); one object per "
                "block, no trailing commas", body[:160]).as_row())
            continue
        entries = payload if isinstance(payload, list) else [payload]
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) != {"tool", "args"}:
                refusals.append(Refusal(
                    "tool-call-invalid",
                    "a tool call is exactly {\"tool\": <name>, \"args\": {...}}", str(entry)[:160]).as_row())
                continue
            name, args = entry["tool"], entry["args"]
            if name not in TOOLS:
                refusals.append(Refusal(
                    "tool-unknown", f"`{name}` is not a declared tool; declared: {sorted(TOOLS)}",
                    name).as_row())
                continue
            if not isinstance(args, dict):
                refusals.append(Refusal("tool-call-invalid", f"{name}.args must be an object",
                                        str(args)[:160]).as_row())
                continue
            try:
                _check_args(name, args)
            except Refusal as refusal:
                refusals.append(refusal.as_row())
                continue
            calls.append({"tool": name, "args": args})
    content = TOOL_BLOCK.sub("", content).strip()
    return {"reasoning": reasoning, "content": content, "calls": calls, "refusals": refusals}


def legacy_parse(output: str) -> dict:
    """The pre-fix behaviour, kept only so a reproduction can show what it did.

    This is the scrape the evidence file describes: any `{...}` in prose is treated as a command
    and printed into the Run block, reasoning is left in the content, and inline one-liners run.
    """
    commands = re.findall(r"\{.*?\}", output, re.S)
    return {"reasoning": "", "content": output, "calls": [], "refusals": [],
            "commands": commands}
