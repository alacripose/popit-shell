"""Fourth wiring pass: the kit learns from the civilian store, and says so in its own ledger."""
from __future__ import annotations

import pathlib

HERE = pathlib.Path(__file__).resolve().parent
KIT = HERE / "cua_devkit"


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


LEARN = '''    def learn_from_civilian(self, store: str | pathlib.Path) -> dict:
        """The kit learns through a civilian driver: the store says what the resident knows.

        A civilian resident's store is the driver's memory. The kit reads it, counts what kinds of
        rows the resident actually holds and records that as an autological learning row — the kit
        acting on itself with the resident's knowledge as the input, not a claim about it.
        """
        store = pathlib.Path(store)
        if not store.is_file():
            return self.record("failure", code="civilian-store-absent", detail=store.as_posix())
        rows = []
        for line in store.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
        by_kind: dict[str, int] = {}
        by_speaker: dict[str, int] = {}
        for row in rows:
            by_kind[str(row.get("kind"))] = by_kind.get(str(row.get("kind")), 0) + 1
            by_speaker[str(row.get("speaker"))] = by_speaker.get(str(row.get("speaker")), 0) + 1
        entry = self.record("act", code="civilian-store-learned",
                            authority="non-authoritative",
                            store=store.as_posix(), rows=len(rows), by_kind=by_kind,
                            by_speaker=by_speaker,
                            store_digest="blake3:" + blake3(store.read_bytes()).hexdigest())
        return {"schema": SCHEMA, "at": iso(), "store": store.as_posix(), "rows": len(rows),
                "by_kind": by_kind, "by_speaker": by_speaker,
                "store_digest": entry["store_digest"], "digest": entry["digest"], "state": "held"}


'''

patch(KIT / "ledger.py", [
    ("    def autology(self, acted: list[str] | None = None) -> dict:",
     LEARN + "    def autology(self, acted: list[str] | None = None) -> dict:"),
])

patch(KIT / "dispatch.py", [
    ("    def _ledger_chain(self, args: dict) -> dict:\n        return self.ledger.chain()",
     "    def _ledger_chain(self, args: dict) -> dict:\n        return self.ledger.chain()\n\n"
     "    def _civilian_learn(self, args: dict) -> dict:\n"
     "        return self.ledger.learn_from_civilian(args[\"store\"])"),
])

patch(KIT / "toolcalls.py", [
    ("    \"ledger_chain\": {\"required\": {}},",
     "    \"ledger_chain\": {\"required\": {}},\n"
     "    \"civilian_learn\": {\"required\": {\"store\": str}},"),
])

RUNNER = HERE / "run_popit_issue_codemode.py"
patch(RUNNER, [
    (" {\"tool\": \"kit_autology\", \"args\": {}},",
     " {\"tool\": \"civilian_learn\", \"args\": {\"store\": \"F:/Documents/deadlock-classic/runlogs/civ01/residents/civ01/knowledge.jsonl\"}},\n"
     " {\"tool\": \"kit_autology\", \"args\": {\"units\": [\"ledger\", \"debian\", \"dispatch\", \"toolcalls\", \"reproduce\", \"harness\"]}},"),
])
