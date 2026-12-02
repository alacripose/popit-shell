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

import os

import json
import subprocess
import sys
from pathlib import Path

from . import surface
from .debian import Debian
from .ledger import Ledger

MAX_OUTPUT = 2000


_KIT_DIGEST = os.environ.get("CUA_DEVKIT_DIGEST", "")
MUTATING = frozenset({"write_file", "run_script", "landing_publish", "store_refresh",
                      "debian_run", "ledger_record"})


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

    def _attest(self, name: str, args: dict) -> dict | None:
        """Refuse a mutating call that carries no attestation of the loaded kit.

        This is the interlock that `civilian-restore/probes/session_account.py` audits after the fact.
        The audit names what went outside the kit; this refuses it before it lands.

        A signature proves *who asked*. This attests *that the kit performed the act*, which is the
        question a devkit gate has to answer, and it keeps dual signatures where the family already
        requires them: surfaces and star records.
        """
        if name not in MUTATING:
            return None
        record = args.get("attestation")
        if not isinstance(record, dict) or not record:
            return {"schema": "popit.cua-devkit-attestation/1", "state": "refused",
                    "refusal": "act-unattested", "tool": name,
                    "detail": "a mutating act must carry the kit's attestation"}
        # An empty ledger has no head, and `rows()[-1]` on it raises `IndexError` — which the test
        # `test_stale_attestation_is_refused` caught against a fresh `tmp_path`. An empty chain is not
        # an error state: it is the first act, and its head is the empty string.
        prior = self.ledger.rows() if self.ledger else []
        head = prior[-1].get("digest", "") if prior else ""
        got_kit = record.get("kit_digest")
        if got_kit and got_kit != _KIT_DIGEST:
            return {"schema": "popit.cua-devkit-attestation/1", "state": "refused",
                    "refusal": "act-attestation-stale", "tool": name,
                    "expected": _KIT_DIGEST, "got": got_kit}
        if record.get("ledger_head", head) != head:
            return {"schema": "popit.cua-devkit-attestation/1", "state": "refused",
                    "refusal": "act-ledger-head-moved", "tool": name,
                    "expected": head, "got": record.get("ledger_head")}
        return None

    def call(self, name: str, args: dict) -> dict:
        attested = self._attest(name, args)
        if attested is not None:
            self.ledger.record('refusal', tool=name,
                               code=attested['refusal'],
                               detail=str(args.get('attestation'))[:200])
            self.receipts.append({'tool': name, 'args': args, 'result': attested})
            return attested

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
