"""Apply the kit wiring edits: ledger + Debian tools registered in dispatch and toolcalls.

Run once. Each edit asserts its anchor exists, so the script refuses rather than writing a
half-patched module.
"""
from __future__ import annotations

import pathlib

HERE = pathlib.Path(__file__).resolve().parent
KIT = HERE / "cua_devkit"


def patch(name: str, edits: list[tuple[str, str]]) -> list[str]:
    path = KIT / name
    text = path.read_text(encoding="utf-8")
    done = []
    for anchor, replacement in edits:
        if replacement.split("\n")[0] in text and anchor not in text:
            done.append(f"{name}: already applied ({replacement.splitlines()[0][:40]})")
            continue
        if anchor not in text:
            raise SystemExit(f"anchor-absent in {name}: {anchor[:60]!r}")
        text = text.replace(anchor, replacement, 1)
        done.append(f"{name}: applied {replacement.splitlines()[0][:40]}")
    path.write_text(text, encoding="utf-8")
    return done


DISPATCH = [
    ("from __future__ import annotations\n\nimport subprocess\nimport sys\nfrom pathlib import Path\n\n"
     "MAX_OUTPUT = 2000\n\n\nclass Dispatch:\n    def __init__(self, root: str | Path):\n"
     "        self.root = Path(root).resolve()\n        self.receipts: list[dict] = []",
     "from __future__ import annotations\n\nimport subprocess\nimport sys\nfrom pathlib import Path\n\n"
     "from .debian import Debian\nfrom .ledger import Ledger\n\n"
     "MAX_OUTPUT = 2000\n\n\nclass Dispatch:\n    def __init__(self, root: str | Path, ledger: Ledger | None = None):\n"
     "        self.root = Path(root).resolve()\n        self.receipts: list[dict] = []\n"
     "        self.ledger = ledger if ledger is not None else Ledger(self.root)\n"
     "        self.debian = Debian(self.ledger)"),
    ("    def call(self, name: str, args: dict) -> dict:\n"
     "        handler = getattr(self, f\"_{name}\", None)\n"
     "        if handler is None:\n            raise ValueError(f\"tool-unknown: {name}\")\n"
     "        result = handler(args)\n"
     "        self.receipts.append({\"tool\": name, \"args\": args, \"result\": result})\n"
     "        return result",
     "    def call(self, name: str, args: dict) -> dict:\n"
     "        handler = getattr(self, f\"_{name}\", None)\n"
     "        if handler is None:\n"
     "            self.ledger.record(\"refusal\", tool=name, code=\"tool-unknown\", detail=name)\n"
     "            raise ValueError(f\"tool-unknown: {name}\")\n"
     "        try:\n            result = handler(args)\n"
     "        except (ValueError, OSError, KeyError) as error:\n"
     "            self.ledger.record(\"refusal\", tool=name,\n"
     "                               code=str(error).split(\":\")[0].strip() or \"refused\",\n"
     "                               detail=str(error)[:300])\n            raise\n"
     "        self.receipts.append({\"tool\": name, \"args\": args, \"result\": result})\n"
     "        self.ledger.record(\"call\", tool=name, args=args, state=result.get(\"state\", \"executed\"))\n"
     "        return result"),
    ("    def _done(self, args: dict) -> dict:\n        return {\"done\": True}",
     "    def _done(self, args: dict) -> dict:\n        return {\"done\": True}\n\n"
     "    def _debian_probe(self, args: dict) -> dict:\n        return self.debian.probe()\n\n"
     "    def _debian_transport(self, args: dict) -> dict:\n        return self.debian.transport()\n\n"
     "    def _debian_run(self, args: dict) -> dict:\n"
     "        return self.debian.run(args[\"command\"], ticket=args.get(\"ticket\"),\n"
     "                               cwd=args.get(\"cwd\") or \"/srv/deadlock-classic\")\n\n"
     "    def _family_bring_forward(self, args: dict) -> dict:\n        return self.ledger.bring_forward()\n\n"
     "    def _ledger_record(self, args: dict) -> dict:\n"
     "        extra = {key: value for key, value in args.items() if key not in (\"kind\", \"authority\")}\n"
     "        return self.ledger.record(args[\"kind\"], authority=args.get(\"authority\", \"non-authoritative\"), **extra)\n\n"
     "    def _kit_autology(self, args: dict) -> dict:\n        return self.ledger.autology(args.get(\"units\"))\n\n"
     "    def _ledger_chain(self, args: dict) -> dict:\n        return self.ledger.chain()"),
]

TOOLCALLS = [
    ("    \"run_script\": {\"required\": {\"path\": str}},\n    \"done\": {\"required\": {}},\n}",
     "    \"run_script\": {\"required\": {\"path\": str}},\n"
     "    \"debian_probe\": {\"required\": {}},\n"
     "    \"debian_transport\": {\"required\": {}},\n"
     "    \"debian_run\": {\"required\": {\"command\": str}},\n"
     "    \"family_bring_forward\": {\"required\": {}},\n"
     "    \"ledger_record\": {\"required\": {\"kind\": str}},\n"
     "    \"ledger_chain\": {\"required\": {}},\n"
     "    \"kit_autology\": {\"required\": {}},\n"
     "    \"done\": {\"required\": {}},\n}"),
]


def main() -> int:
    for line in patch("dispatch.py", DISPATCH) + patch("toolcalls.py", TOOLCALLS):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
