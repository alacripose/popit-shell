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

import json
import os
import subprocess
import sys
from pathlib import Path

from blake3 import blake3

from . import surface
from .debian import Debian
from .ledger import Ledger

MAX_OUTPUT = 2000
# A kit act may take as long as it takes. The `timeout=120` this replaces came in with commit
# 0e12f79 (2026-11-29) as part of landing the kit, and no owner instruction authorises it: it was
# a bound an agent wrote, and it silently reshaped work to fit a number nobody asked for. A bound
# is now the owner's, named once in the environment, and absent by default.
RUN_TIMEOUT = (float(os.environ["POPIT_KIT_RUN_TIMEOUT"])
               if os.environ.get("POPIT_KIT_RUN_TIMEOUT") else None)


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

    def _row_args(self, name: str, args: dict) -> dict:
        """The args a ledger row keeps.

        A write's content is the file itself, so the row keeps its digest and byte count
        instead of a second copy of the document. A path is kept relative to the root,
        because an absolute path carries the owner's home directory into a record that is
        published with the project.
        """
        kept = dict(args)
        if "content" in kept:
            body = str(kept.pop("content")).encode("utf-8")
            kept["content_digest"] = "blake3:" + blake3(body).hexdigest()
            kept["bytes"] = len(body)
        if "path" in kept:
            try:
                kept["path"] = str(Path(str(kept["path"])).resolve().relative_to(self.root))
            except ValueError:
                kept["path"] = Path(str(kept["path"])).name
        return kept

    def call(self, name: str, args: dict) -> dict:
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
            self.ledger.record("call", tool=name, args=self._row_args(name, args),
                               state="refused")
            return refused
        self.receipts.append({"tool": name, "args": args, "result": result})
        self.ledger.record("call", tool=name, args=self._row_args(name, args),
                           state=result.get("state", "executed"))
        return result

    def _read_file(self, args: dict) -> dict:
        path = self._inside(args["path"])
        return {"path": str(path), "content": path.read_text(encoding="utf-8", errors="replace")}

    def _write_file(self, args: dict) -> dict:
        """Write one file and receipt it.

        The receipt is the point: the row carries the path, the byte count and the blake3 of
        the bytes written, so a reader can say which bytes landed and a gate can hold a claim
        about a reword to a write it can see. The row is an `act` with `tool="fs.write"`, the
        same shape the driver journal uses, so one reader serves both doors.
        """
        path = self._inside(args["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        body = args["content"].encode("utf-8")
        path.write_bytes(body)
        digest = "blake3:" + blake3(body).hexdigest()
        # `file_digest`, not `digest`: the ledger's own `digest` is the row's chained digest,
        # and a row that overwrote it with the file's would break the chain it is part of.
        self.ledger.record("act", tool="fs.write", paths=[str(path.relative_to(self.root))],
                           file_digest=digest, bytes=len(body),
                           ticket=args.get("ticket", ""))
        return {"path": str(path), "bytes": len(body), "digest": digest}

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
        if path.name in ("app_store.py", "landing_publish.py", "civilian_agent.py", "civilian_socratic.py"):
            raise ValueError(f"work-outside-devkit: {path.name} is called by its declared devkit tool")
        if path.suffix.lower() not in (".py", ".sh", ".ps1"):
            raise ValueError("script-required: run_script takes a script file path")
        if path.suffix.lower() == ".py":
            command = [sys.executable, str(path)]
        elif path.suffix.lower() == ".sh":
            command = ["bash", str(path)]
        else:
            command = ["powershell.exe", "-NoProfile", "-File", str(path)]
        proc = subprocess.run(command, capture_output=True, text=True, timeout=RUN_TIMEOUT,
                              cwd=str(self.root), encoding="utf-8", errors="replace")
        return {"path": str(path), "exit": proc.returncode,
                "stdout": proc.stdout[-MAX_OUTPUT:], "stderr": proc.stderr[-MAX_OUTPUT:]}

    def _done(self, args: dict) -> dict:
        return {"done": True}

    def _surface_admit(self, args: dict) -> dict:
        return surface.admit(args["url"], None)

    def _store_refresh(self, args: dict) -> dict:
        ticket = args["ticket"].strip()
        if not ticket or any(ch not in "0123456789abcdefABCDEF" for ch in ticket):
            raise ValueError("store-ticket-refused: a hexadecimal ticket is required")
        return self.debian.run("python3 tools/app_store.py", ticket=ticket, cwd="/srv/popit-shell")

    def _landing_publish(self, args: dict) -> dict:
        name = args["name"].strip()
        ticket = args["ticket"].strip()
        if not name or any(ch not in "abcdefghijklmnopqrstuvwxyz0123456789-" for ch in name):
            raise ValueError("landing-name-refused: use lowercase letters, digits and hyphens")
        if not ticket or any(ch not in "0123456789abcdefABCDEF" for ch in ticket):
            raise ValueError("landing-ticket-refused: a hexadecimal ticket is required")
        command = f"python3 tools/landing_publish.py --name {name} --ticket {ticket} --driver devkit"
        return self.debian.run(command, ticket=ticket, cwd="/srv/popit-shell")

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
