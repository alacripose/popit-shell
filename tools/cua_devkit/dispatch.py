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


# Every tool that can write something, derived from what the handlers actually do rather than
# hand-listed. A hand-list is how five writing handlers (`civilian_learn`, `debian_probe`,
# `debian_transport`, `family_bring_forward`, `kit_autology`) sat outside the first version of this set
# while all five appended to the ledger. `test_a_mutating_handler_must_be_declared` reads the source
# and refuses a new writing handler that is not named here.
MUTATING = frozenset({
    "write_file", "run_script", "landing_publish", "store_refresh",
    "debian_run", "debian_probe", "debian_transport",
    "ledger_record", "civilian_learn", "family_bring_forward", "kit_autology",
    "surface_admit", "surface_admit_dual",
})

# The kit digest an attestation is checked against. **Unset is a refusal, not a bypass**: the first
# version defaulted to "" and compared falsily, so an unset variable disabled the check.
def kit_digest() -> str:
    """The digest of the kit that is running, computed from its own module files.

    The first version read this from `CUA_DEVKIT_DIGEST` only. Unset — the default, and the state in
    CI — that produced an empty digest, so `kit_attestation()` handed `Dispatch` an attestation the
    interlock correctly refused, and the kit refused its own `reproduce.py`. A gate that cannot boot
    the thing it guards is not strict, it is broken. So the digest is computed, and the environment
    variable is an override for a relocated tree rather than a precondition for existing.
    """
    override = os.environ.get("CUA_DEVKIT_DIGEST", "")
    if override:
        return override
    here = pathlib.Path(__file__).resolve().parent
    h = hashlib.blake3() if hasattr(hashlib, "blake3") else hashlib.sha256()
    for path in sorted(here.glob("*.py")):
        h.update(path.name.encode("utf-8"))
        h.update(path.read_bytes())
    return "blake3:" + h.hexdigest()


# The computed digest is cached after the first call. `_KIT_DIGEST` is empty at import time because
# the kit's own files are not all loaded yet; it is filled on first use.
_KIT_DIGEST = ""


def _effective_digest() -> str:
    """The kit's digest, computed once and cached.

    A cache with no assignment behind it is the bug this line exists to avoid: an earlier version
    referenced `_KIT_DIGEST` but deleted the assignment, so every call raised `NameError` and every
    gate that calls it reported a total refusal rather than a single failure.
    """
    global _KIT_DIGEST
    if not _KIT_DIGEST:
        _KIT_DIGEST = kit_digest()
    return _KIT_DIGEST


def kit_attestation() -> dict:
    """The kit's attestation of itself, for the kit's own code paths.

    `reproduce.py` and `harness.py` are not outside work: they are the devkit exercising the devkit.
    They prove which kit they are by naming its computed digest. Nothing else — see `_attest`.
    """
    return {"kit_digest": _effective_digest()}


class Dispatch:
    def __init__(self, root: str | Path, ledger: Ledger | None = None,
                 attestation: dict | None = None):
        self.root = Path(root).resolve()
        self.receipts: list[dict] = []
        self.ledger = ledger if ledger is not None else Ledger(self.root)
        self.attestation = attestation
        self.debian = Debian(self.ledger)

    def _inside(self, raw: str) -> Path:
        path = (self.root / raw).resolve() if not Path(raw).is_absolute() else Path(raw).resolve()
        if path != self.root and self.root not in path.parents:
            raise ValueError(f"path-refused: {raw} is outside {self.root}")
        return path

    def _attest(self, name: str) -> dict | None:
        """Refuse a mutating act on a `Dispatch` that has not proven which kit it is.

        Trust belongs to the **instance**. Three earlier designs put it on the call — once inside
        `args`, which the tool schema rejects, and twice on the envelope — and each was tautological: a
        call that reaches `Dispatch.call` is already carried by the kit, so asking it to say so
        answers a question nobody asked. What the interlock can gate is whether the instance doing the
        writing is a kit the owner can name.

        The attestation carries `kit_digest` **and nothing else**. An earlier version also pinned the
        ledger head, which made the instance refuse itself: it named a head at construction and then
        moved that head by writing through it. The head is checked in `Ledger.record`, which is the
        only place it can be checked soundly.
        """
        if name not in MUTATING:
            return None
        if not self.attestation:
            return {"schema": "popit.cua-devkit-attestation/1", "state": "refused",
                    "refusal": "act-unattested", "tool": name,
                    "detail": "this Dispatch holds no kit attestation, so it cannot write"}
        actual = _effective_digest()
        if not actual:
            return {"schema": "popit.cua-devkit-attestation/1", "state": "refused",
                    "refusal": "act-attestation-unconfigured", "tool": name,
                    "detail": "the kit could not compute its own digest"}
        got_kit = self.attestation.get("kit_digest")
        if got_kit != actual:
            return {"schema": "popit.cua-devkit-attestation/1", "state": "refused",
                    "refusal": "act-attestation-stale", "tool": name,
                    "expected": actual, "got": got_kit}
        return None

    def call(self, name: str, args: dict, envelope: dict | None = None) -> dict:
        # A mutating name with no handler is its own refusal, and it fires **before** the attestation
        # check so a genuine `tool-unknown` is not masked by a missing signature.
        if name in MUTATING and not hasattr(self, f"_{name}"):
            unknown = {"schema": "popit.cua-devkit-attestation/1", "state": "refused",
                       "refusal": "act-mutating-tool-unknown", "tool": name,
                       "detail": "declared mutating, but the kit has no handler for it"}
            self.receipts.append({"tool": name, "args": args, "result": unknown})
            return unknown
        # A mutating name with no handler is its own refusal, and it fires **before** the attestation
        # check so a genuine `tool-unknown` is not masked by a missing signature.
        if name in MUTATING and not hasattr(self, f"_{name}"):
            unknown = {"schema": "popit.cua-devkit-attestation/1", "state": "refused",
                       "refusal": "act-mutating-tool-unknown", "tool": name,
                       "detail": "declared mutating, but the kit has no handler for it"}
            self.receipts.append({"tool": name, "args": args, "result": unknown})
            return unknown
        # A mutating name with no handler is its own refusal, and it fires **before** the attestation
        # check so a genuine `tool-unknown` is not masked by a missing signature.
        if name in MUTATING and not hasattr(self, f"_{name}"):
            unknown = {"schema": "popit.cua-devkit-attestation/1", "state": "refused",
                       "refusal": "act-mutating-tool-unknown", "tool": name,
                       "detail": "declared mutating, but the kit has no handler for it"}
            self.receipts.append({"tool": name, "args": args, "result": unknown})
            return unknown
        # A mutating name with no handler is its own refusal, and it fires **before** the attestation
        # check so a genuine `tool-unknown` is not masked by a missing signature.
        if name in MUTATING and not hasattr(self, f"_{name}"):
            unknown = {"schema": "popit.cua-devkit-attestation/1", "state": "refused",
                       "refusal": "act-mutating-tool-unknown", "tool": name,
                       "detail": "declared mutating, but the kit has no handler for it"}
            self.receipts.append({"tool": name, "args": args, "result": unknown})
            return unknown
        # A mutating name with no handler is its own refusal, and it fires **before** the attestation
        # check so a genuine `tool-unknown` is not masked by a missing signature.
        if name in MUTATING and not hasattr(self, f"_{name}"):
            unknown = {"schema": "popit.cua-devkit-attestation/1", "state": "refused",
                       "refusal": "act-mutating-tool-unknown", "tool": name,
                       "detail": "declared mutating, but the kit has no handler for it"}
            self.receipts.append({"tool": name, "args": args, "result": unknown})
            return unknown
        attested = self._attest(name)
        if attested is not None:
            if self.ledger:
                self.ledger.record("refusal", tool=name, code=attested["refusal"],
                                   detail=(self.attestation or {}).get("kit_digest", "")[:80])
            self.receipts.append({"tool": name, "args": args, "result": attested})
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
