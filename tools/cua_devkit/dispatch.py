"""Execute validated dev-kit calls inside one workspace root.

Only the calls `toolcalls.TOOLS` declares reach this module, and every path is resolved inside the
root the kit was started with. Probes run as script files through `run_script`; there is no
`python -c` door here, by construction.

Every result passes `surface.guard` before it is returned: a result that carries a link-shaped value
must carry an admitted surface (https and the family dual signature), otherwise the call is refused
by name, the refusal is the result, and the ledger records it. The kit does not hand a person a
lowered security surface.
"""

from __future__ import annotations

import hashlib
import pathlib
import os

import json
import subprocess
import sys
from pathlib import Path

from . import surface
from .debian import Debian
from .ledger import Ledger

MAX_OUTPUT = 2000


# Every tool that can write something, and **why** it can. This replaces a hand-listed set that
# under-counted five writers, and a source scan that over-counted docstring mentions and then found only
# one real caller. Each entry names the route by which the handler reaches `Ledger.record`, so the
# inventory is checkable in both directions: a declared tool with no handler is caught, and a handler
# that reaches the ledger by an undeclared route is caught.
#
# The tools that can write something, and the route each one measured. Kept because an inventory of the
# kit's write surface is worth having and worth testing; it is **not** an interlock — see the note below.
#
# Route kinds, as measured by calling each handler and checking what changed:
#   ledger   the handler appends to the ledger itself (directly or through `Ledger`/`Debian`)
#   file     the handler writes a file under the root
#
# `write_file` and `run_script` are `file` **and** every call also appends a `call` row, because
# `Dispatch.call` records every call. That row is not the handler writing — it is the door recording —
# so the route column names what the handler adds beyond that.
#
# Two earlier versions of this list were wrong in opposite directions: a hand-listed set that omitted five
# writers, and a source scan that counted docstring mentions and then found only one. The route column is
# asserted, not derived, so it has been wrong before; `test_every_declared_writer_has_a_handler` catches a
# tool with no handler, and `test_a_declared_file_route_actually_writes` catches a route that lies.
WRITE_ROUTES = {
    "write_file":            "file",
    "run_script":            "file",
    "debian_run":            "ledger",
    "debian_probe":          "ledger",
    "debian_transport":      "ledger",
    "ledger_record":         "ledger",
    "civilian_learn":        "ledger",
    "family_bring_forward":  "ledger",
    "kit_autology":          "ledger",
    "surface_admit":         "none",
    "surface_admit_dual":    "none",
}

MUTATING = frozenset(WRITE_ROUTES)

# The kit digest an attestation is checked against. **Unset is a refusal, not a bypass**: the first
# version defaulted to "" and compared falsily, so an unset variable disabled the check.


class Dispatch:
    def __init__(self, root: str | Path, ledger: Ledger | None = None):
        self.root = Path(root).resolve()
        self.receipts: list[dict] = []
        self.ledger = ledger if ledger is not None else Ledger(self.root)
        self.debian = Debian(self.ledger)

    def _inside(self, raw: str) -> Path:
        path = (self.root / raw).resolve() if not Path(raw).is_absolute() else Path(raw).resolve()
        if path != self.root and self.root not in path.parents:
            raise ValueError(f"path-refused: {raw} is outside {self.root}")
        return path


    def call(self, name: str, args: dict, envelope: dict | None = None) -> dict:


        if name in MUTATING and not hasattr(self, f"_{name}"):
            unknown = {"schema": "popit.cua-devkit-attestation/1", "state": "refused",
                       "refusal": "act-mutating-tool-unknown", "tool": name,
                       "detail": "declared mutating, but the kit has no handler for it"}
            self.receipts.append({"tool": name, "args": args, "result": unknown})
            return unknown
        handler = getattr(self, f"_{name}", None)
        if handler is None:
            self.ledger.record("refusal", tool=name, code="tool-unknown", detail=name)
            raise ValueError(f"tool-unknown: {name}")
        try:
            result = handler(args)
        except (ValueError, OSError, KeyError) as error:
            self.ledger.record("refusal", tool=name,
                               code=str(error).split(":")[0].strip() or "refused",
                               detail=str(error)[:300])
            raise
        refused = surface.guard(result)
        if refused is not None:
            self.receipts.append({"tool": name, "args": args, "result": refused})
            self.ledger.record("refusal", tool=name, code=refused["refusal"],
                               detail=f"{refused['field']} {refused['url_digest']}",
                               authority="non-authoritative")
            self.ledger.record("call", tool=name, args=args, state="refused")
            return refused
        self.receipts.append({"tool": name, "args": args, "result": result})
        self.ledger.record("call", tool=name, args=args, state=result.get("state", "executed"))
        return result

    def _read_file(self, args: dict) -> dict:
        path = self._inside(args["path"])
        return {"path": str(path), "content": path.read_text(encoding="utf-8", errors="replace")}

    def _write_file(self, args: dict) -> dict:
        path = self._inside(args["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(args["content"], encoding="utf-8")
        return {"path": str(path), "bytes": len(args["content"].encode("utf-8"))}

    def _list_dir(self, args: dict) -> dict:
        path = self._inside(args["path"])
        return {"entries": sorted(entry.name for entry in path.iterdir())}

    def _search(self, args: dict) -> dict:
        pattern = args["pattern"]
        hits = []
        for path in sorted(self.root.rglob("*")):
            if not path.is_file() or path.stat().st_size > 400_000:
                continue
            try:
                for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    if pattern in line:
                        hits.append(f"{path.relative_to(self.root)}:{number}")
                        break
            except OSError:
                continue
            if len(hits) >= 20:
                break
        return {"pattern": pattern, "hits": hits}

    def _run_script(self, args: dict) -> dict:
        path = self._inside(args["path"])
        if path.suffix.lower() not in (".py", ".sh", ".ps1"):
            raise ValueError("script-required: run_script takes a script file path")
        if path.suffix.lower() == ".py":
            command = [sys.executable, str(path)]
        elif path.suffix.lower() == ".sh":
            command = ["bash", str(path)]
        else:
            command = ["powershell.exe", "-NoProfile", "-File", str(path)]
        proc = subprocess.run(command, capture_output=True, text=True, timeout=120,
                              cwd=str(self.root), encoding="utf-8", errors="replace")
        return {"path": str(path), "exit": proc.returncode,
                "stdout": proc.stdout[-MAX_OUTPUT:], "stderr": proc.stderr[-MAX_OUTPUT:]}

    def _done(self, args: dict) -> dict:
        return {"done": True}

    def _surface_admit(self, args: dict) -> dict:
        return surface.admit(args["url"], None)

    def _surface_admit_dual(self, args: dict) -> dict:
        try:
            signers = json.loads(args["signers"])
        except json.JSONDecodeError as error:
            raise ValueError(f"surface-signers-malformed: {error.msg}") from error
        return surface.admit(args["url"], signers)

    def _debian_probe(self, args: dict) -> dict:
        return self.debian.probe()

    def _debian_transport(self, args: dict) -> dict:
        return self.debian.transport()

    def _debian_run(self, args: dict) -> dict:
        return self.debian.run(args["command"], ticket=args.get("ticket"),
                               cwd=args.get("cwd") or "/srv/deadlock-classic")

    def _family_bring_forward(self, args: dict) -> dict:
        return self.ledger.bring_forward()

    def _ledger_record(self, args: dict) -> dict:
        extra = {key: value for key, value in args.items() if key not in ("kind", "authority")}
        return self.ledger.record(args["kind"], authority=args.get("authority", "non-authoritative"), **extra)

    def _kit_autology(self, args: dict) -> dict:
        return self.ledger.autology(args.get("units"))

    def _ledger_chain(self, args: dict) -> dict:
        return self.ledger.chain()

    def _civilian_learn(self, args: dict) -> dict:
        return self.ledger.learn_from_civilian(args["store"])
