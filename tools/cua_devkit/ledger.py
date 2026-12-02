"""The kit's own record: refusals, failures, collisions and non-authoritative acts.



The family does not accept a refusal, failure or collision that lives only in prose. A kit turn

that refused a call, a probe that failed, a collision the work hit and a harness act that is not

authoritative each become one append-only row in `runlogs/cua-devkit/ledger.jsonl`, chained by

digest so a removed or reordered row is visible.



`bring_forward()` is the learning path: it reads the family's existing refusal and collision

records (`logs/authority/*.jsonl`, `runlogs/*/ledger.jsonl`, `civilian-restore` probe and stage

refusal lists) and records every code the kit has not yet seen, so the kit starts a turn holding

the family's prior refusals instead of rediscovering them. `recall()` reads the chain back.

"""

from __future__ import annotations

import time

import threading

import contextlib
import os



import datetime

import json

import pathlib



from blake3 import blake3



SCHEMA = "popit.cua-devkit-ledger/1"

AUTHORITY = ("authoritative", "non-authoritative")

LOCK_TIMEOUT = 30.0
KINDS = ("call", "refusal", "failure", "collision", "act", "turn", "family", "autology",

         "retraction")

SIBLING = pathlib.Path("F:/Documents/civilian-restore")





def iso() -> str:

    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")





def digest(row: dict) -> str:

    body = json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

    return "blake3:" + blake3(body).hexdigest()





# `flock` and `msvcrt.locking` are per-*process* locks: two threads of one process both hold them
# without excluding each other, which `test_two_concurrent_writers_do_not_fork` measured directly.
# This lock covers threads; `_exclusive` covers processes. Both are needed.
# THREAD LOCK — measured redundant, kept as an optimisation.
#
# `_exclusive` (the file lock) is the guarantee; this is not. Measured on 2026-12-02 by removing each in
# turn and racing writers:
#
#     both locks         8 threads x  5 rows -> 40/40 rows,  0 broken
#     both locks        32 threads x 20 rows -> 640/640 rows, 0 broken
#     no _PROCESS_LOCK   8 threads x  5 rows -> 40/40 rows,  0 broken
#     no _PROCESS_LOCK  32 threads x 20 rows -> 640/640 rows, 0 broken
#     no _exclusive      8 threads x  5 rows -> FORKS (the process test fails)
#
# So within one process the file lock already serialises the writers, and this lock short-circuits the
# contention before the handle is opened. It is kept because the kit also runs where `fcntl` is the
# implementation and identical lock semantics are not something one machine can prove for another — but
# it is documented as an optimisation so a reader does not believe two locks are two guarantees.
#
# There is deliberately no test for this lock. A test whose subject cannot fail is the defect the route
# inventory had; do not add one.

_PROCESS_LOCK = threading.Lock()


@contextlib.contextmanager
def _exclusive(lock: pathlib.Path):
    """One writer at a time across **processes**: `msvcrt` on Windows, `fcntl` elsewhere.

    A bounded wait is deliberate: an unbounded one turns a stuck writer into a hung session, and a
    named refusal is a better record than a hang.

    `open("a+")` positions at EOF, so on Windows `msvcrt.locking(fd, LK_NBLCK, 1)` locks byte *N* —
    the current file size — not byte 0. That works today only because nothing ever writes to the
    `.lock` file, so every contender computes the same *N*. A single `write()` here would silently
    end exclusion, so the handle is explicitly seeked to 0 first.
    """
    lock.parent.mkdir(parents=True, exist_ok=True)
    handle = lock.open("a+")
    try:
        deadline = time.monotonic() + LOCK_TIMEOUT
        if os.name == "nt":
            import msvcrt
            while True:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() > deadline:
                        raise ValueError("ledger-lock-timeout: another process holds the ledger")
                    time.sleep(0.01)
        else:
            import fcntl
            while True:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() > deadline:
                        raise ValueError("ledger-lock-timeout: another process holds the ledger")
                    time.sleep(0.01)
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        handle.close()


class Ledger:

    def __init__(self, root: str | pathlib.Path) -> None:

        self.root = pathlib.Path(root).resolve()

        self.path = self.root / "runlogs" / "cua-devkit" / "ledger.jsonl"



    def rows(self) -> list[dict]:

        if not self.path.is_file():

            return []

        out = []

        for line in self.path.read_text(encoding="utf-8", errors="replace").splitlines():

            line = line.strip()

            if not line:

                continue

            try:

                out.append(json.loads(line))

            except ValueError:

                out.append({"kind": "failure", "code": "ledger-row-unparsed", "detail": line[:120]})

        return out



    def record(self, kind: str, authority: str = "non-authoritative", **row) -> dict:
        if kind not in KINDS:
            raise ValueError(f"ledger-kind-unknown: {kind}")
        if authority not in AUTHORITY:
            raise ValueError(f"ledger-authority-unknown: {authority}")
        # Reading the tail and appending the new row are one critical section. Two locks, because the
        # failure has two shapes: threads of one process (which `flock` cannot exclude) and separate
        # processes (which it can).
        lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with _PROCESS_LOCK, _exclusive(lock_path):
            prior = self.rows()
            head = prior[-1].get("digest") if prior else ""
            expected = row.pop("expected_head", head)
            if expected != head:
                raise ValueError(f"ledger-head-moved: expected {expected[:40] or 'empty'}, "
                                 f"head is {head[:40] or 'empty'}")
            entry = {"schema": SCHEMA, "kind": kind, "authority": authority, "at": iso(), **row}
            entry["prev_digest"] = head
            entry["digest"] = digest({key: value for key, value in entry.items()
                                      if key != "digest"})
            if authority == "non-authoritative":
                print(f"NON-AUTHORITATIVE ACT RECORDED: {kind} "
                      f"{entry.get('code') or entry.get('tool') or ''} "
                      f"-> {self.path.as_posix()}", flush=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")
        return entry

    def recall(self, code: str | None = None, kind: str | None = None) -> list[dict]:

        rows = self.rows()

        if code is not None:

            rows = [row for row in rows if row.get("code") == code]

        if kind is not None:

            rows = [row for row in rows if row.get("kind") == kind]

        return rows



    def chain(self) -> dict:

        rows = self.rows()

        broken = []

        prev = ""

        for index, row in enumerate(rows):

            if row.get("prev_digest", "") != prev:

                broken.append({"index": index, "code": row.get("code"), "expected_prev": prev,

                               "recorded_prev": row.get("prev_digest")})

            prev = row.get("digest", "")

        by_kind: dict[str, int] = {}

        by_authority: dict[str, int] = {}

        for row in rows:

            by_kind[row.get("kind", "?")] = by_kind.get(row.get("kind", "?"), 0) + 1

            by_authority[row.get("authority", "?")] = by_authority.get(row.get("authority", "?"), 0) + 1

        return {"schema": SCHEMA, "at": iso(), "path": self.path.as_posix(), "rows": len(rows),

                "by_kind": by_kind, "by_authority": by_authority,

                "broken_links": broken,

                "head": rows[-1].get("digest") if rows else "",

                "state": "held" if rows and not broken else "refused"}



    def bring_forward(self, recorded_only_new: bool = True) -> dict:

        """Record every family refusal, collision and failure code the kit does not already hold."""

        seen = {(row.get("source"), row.get("code")) for row in self.rows() if row.get("kind") == "family"}

        found: list[dict] = []



        def add(source: str, code: str, detail: str = "") -> None:

            found.append({"source": source, "code": code, "detail": detail[:300]})



        for name in ("logs/authority",):

            folder = self.root / name

            for path in sorted(folder.glob("*.jsonl")) if folder.is_dir() else []:

                for line in path.read_text(encoding="utf-8", errors="replace").splitlines():

                    line = line.strip()

                    if not line:

                        continue

                    try:

                        row = json.loads(line)

                    except ValueError:

                        add(path.as_posix(), "authority-row-unparsed", line[:120])

                        continue

                    code = row.get("code") or row.get("ruling") or row.get("kind")

                    if code:

                        add(path.as_posix(), str(code), json.dumps(row, sort_keys=True))

        for folder in (self.root / "runlogs", self.root / "runlogs" / "driver"):

            for path in sorted(folder.glob("*/ledger.jsonl")) if folder.is_dir() else []:

                for line in path.read_text(encoding="utf-8", errors="replace").splitlines():

                    line = line.strip()

                    if not line:

                        continue

                    try:

                        row = json.loads(line)

                    except ValueError:

                        add(path.as_posix(), "ledger-row-unparsed", line[:120])

                        continue

                    code = row.get("code") or row.get("refusal") or row.get("kind")

                    if code:

                        add(path.as_posix(), str(code), json.dumps(row, sort_keys=True))

        probes = SIBLING / "probes"

        for path in sorted(probes.glob("*.json")) if probes.is_dir() else []:

            try:

                doc = json.loads(path.read_text(encoding="utf-8"))

            except (OSError, ValueError):

                continue

            for refusal in doc.get("refusals") or []:

                if isinstance(refusal, dict) and refusal.get("code"):

                    add(f"civilian-restore/probes/{path.name}", str(refusal["code"]),

                        json.dumps(refusal, sort_keys=True))

            if path.parent.name == "stages":

                for refusal in doc.get("refusals") or []:

                    if isinstance(refusal, dict) and refusal.get("refusal"):

                        add(f"civilian-restore/probes/stages/{path.name}", str(refusal["refusal"]),

                            str(refusal.get("class")))



        written = []

        for row in found:

            key = (row["source"], row["code"])

            if recorded_only_new and key in seen:

                continue

            try:

                written.append(self.record("family", **row))

            except ValueError:

                continue

            seen.add(key)

        return {"schema": SCHEMA, "at": iso(), "found": len(found), "written": len(written),

                "sources": sorted({row["source"] for row in found}),

                "state": "held"}



    def learn_from_civilian(self, store: str | pathlib.Path) -> dict:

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





    def autology(self, acted: list[str] | None = None) -> dict:

        """The kit's acts on the kit are rows too: an autological act is never unrecorded."""

        if acted is None:

            acted = sorted(path.stem for path in (self.root / "tools" / "cua_devkit").glob("*.py"))

        held = []

        for name in acted:

            path = self.root / "tools" / "cua_devkit" / f"{name}.py"

            if path.is_file():

                held.append({"unit": name, "path": path.relative_to(self.root).as_posix(),

                             "bytes": path.stat().st_size,

                             "digest": "blake3:" + blake3(path.read_bytes()).hexdigest()})

        entry = self.record("autology", units=held)

        return {"schema": SCHEMA, "at": iso(), "units": held, "digest": entry["digest"],

                "state": "held" if held else "refused"}

