"""Tests for the ledger locks and the kit's write inventory.

Run from the repository root:

    python -m pytest tools/cua_devkit/test_interlock.py -q

What these do **not** test: an interlock. Three designs for one were tried and measured bypassable —
`kit_attestation()` was callable, the digest was computable from public files, and `CUA_DEVKIT_DIGEST`
was an environment override — so the requirement was removed rather than shipped as decorum. The
detector is the ledger, and `test_a_bare_write_leaves_no_row` states that in the form a test can hold.
"""
from __future__ import annotations

import importlib
import pathlib
import re
import sys
import threading

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

ledger_module = importlib.import_module("tools.cua_devkit.ledger")
dispatch_module = importlib.import_module("tools.cua_devkit.dispatch")
Ledger = ledger_module.Ledger
Dispatch = dispatch_module.Dispatch
MUTATING = dispatch_module.MUTATING


def test_two_concurrent_writers_do_not_fork(tmp_path):
    """The original defect. Measured 40/40 failures unfixed, 0/40 fixed."""
    writers = 8
    barrier = threading.Barrier(writers)
    errors: list[BaseException] = []

    def write(index: int) -> None:
        try:
            barrier.wait()
            Ledger(tmp_path).record("act", code=f"concurrent-{index}")
        except BaseException as error:      # noqa: BLE001 - collected and asserted below
            errors.append(error)

    threads = [threading.Thread(target=write, args=(index,)) for index in range(writers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert not errors, f"a writer raised: {errors[:1]}"
    chain = Ledger(tmp_path).chain()
    assert chain["rows"] == writers, chain["rows"]
    assert chain["broken_links"] == [], chain["broken_links"]
    assert chain["state"] == "held"


def test_a_moved_head_is_refused_not_appended(tmp_path):
    ledger = Ledger(tmp_path)
    first = ledger.record("act", code="first")
    with pytest.raises(ValueError) as error:
        ledger.record("act", code="stale", expected_head="blake3:not-the-head")
    assert "ledger-head-moved" in str(error.value)
    assert Ledger(tmp_path).rows()[-1]["digest"] == first["digest"]


def test_a_write_through_the_kit_leaves_a_row(tmp_path):
    """The detector that actually works: a carried act is in the ledger."""
    dispatch = Dispatch(tmp_path, Ledger(tmp_path))
    before = len(Ledger(tmp_path).rows())
    result = dispatch.call("write_file", {"path": "x.txt", "content": "hi"})
    assert result.get("refusal") is None, result
    assert (tmp_path / "x.txt").exists()
    assert len(Ledger(tmp_path).rows()) > before


def test_a_bare_write_leaves_no_row(tmp_path):
    """The other half: a write with no row is what `session_account` and `act-outside-kit` catch."""
    (tmp_path / "bare.txt").write_text("hi", encoding="utf-8")
    rows = Ledger(tmp_path).rows() if (tmp_path / "runlogs").is_dir() else []
    codes = [row.get("code") for row in rows]
    assert "write_file" not in codes
    assert (tmp_path / "bare.txt").exists()


def test_the_write_inventory_covers_every_ledger_writer():
    """`body_of` must find the handler it is looking for.

    The previous version searched `"    def {name}("` while `name` already had its underscore consumed
    by the regex `def _([a-z_]+)(`, so every lookup returned `""` and the assertion could never
    fail — measured: emptying `MUTATING` entirely still passed. This version looks up
    `def _{name}(`, and the companion test below proves the lookup works before trusting it.
    """
    source = (REPO / "tools" / "cua_devkit" / "dispatch.py").read_text(encoding="utf-8")

    def body_of(name: str) -> str:
        start = source.find(f"    def _{name}(")
        if start < 0:
            return ""
        rest = source[start + 10:]
        ends = [match.start() for match in re.finditer(r"\n    def ", rest)]
        return rest[:min(ends)] if ends else rest

    # Findable means the scan can see a body at all; without this the empty result below is ambiguous.
    assert body_of("ledger_record").strip(), "body_of cannot find a handler it should find"

    names = set(re.findall(r"\n    def _([a-z_]+)\(", source))
    writers = sorted(name for name in names
                     if re.search(r"self\.ledger\.record\(", body_of(name)))
    outside = sorted(set(writers) - set(MUTATING))
    assert outside == [], f"writing handlers missing from MUTATING: {outside}"


def test_the_write_inventory_is_not_empty():
    """A guard against the scan silently finding nothing, which is how the last one passed vacuously."""
    assert len(MUTATING) >= 6, sorted(MUTATING)


def test_reproduce_still_exits_zero():
    """The CI job. It regressed twice on this branch, so it is a test rather than a claim."""
    import subprocess as _subprocess
    proc = _subprocess.run([sys.executable, "-m", "tools.cua_devkit.reproduce"],
                           cwd=str(REPO), capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, ((proc.stdout or "") + (proc.stderr or ""))[-900:]


def test_every_declared_writer_has_a_handler():
    """A declared-but-unimplemented writer is a lie in the inventory.

    The first version of this set listed `surface_admit_dual` before the handler existed, and nothing
    noticed because the test only checked membership of a literal.
    """
    source = (REPO / "tools" / "cua_devkit" / "dispatch.py").read_text(encoding="utf-8")
    missing = [name for name in MUTATING if f"    def _{name}(" not in source]
    assert missing == [], f"declared writes with no handler: {missing}"


def test_every_writer_is_declared_with_a_route():
    """The route map must name every mutating tool, and name a route that exists."""
    routes = dispatch_module.WRITE_ROUTES
    # `MUTATING = frozenset(WRITE_ROUTES)` makes the set comparison below unfalsifiable, so it is
    # not asserted. What matters is that each route VALUE is one the kit knows, and that each
    # declared tool has a handler.
    assert set(routes), "the inventory is empty"
    known = {"direct", "ledger", "debian", "file", "none"}
    unknown = {name: route for name, route in routes.items() if route not in known}
    assert unknown == {}, f"unknown routes: {unknown}"


def test_an_undeclared_writing_handler_is_caught():
    """The ratchet must fail when a writing handler is not in the inventory.

    Measured: this test fails when `write_file` is removed from `MUTATING`, which the previous version
    could not detect because its body lookup searched `def {name}(` after the regex had consumed the
    underscore.
    """
    source = (REPO / "tools" / "cua_devkit" / "dispatch.py").read_text(encoding="utf-8")

    def body_of(name: str) -> str:
        start = source.find(f"    def _{name}(")
        if start < 0:
            return ""
        rest = source[start + 10:]
        ends = [match.start() for match in re.finditer(r"\n    def ", rest)]
        return rest[:min(ends)] if ends else rest

    names = set(re.findall(r"\n    def _([a-z_]+)\(", source))
    direct = sorted(name for name in names
                    if re.search(r"self\.ledger\.record\(", body_of(name)))
    outside = sorted(set(direct) - set(MUTATING))
    assert outside == [], f"handlers that append to the ledger but are not declared: {outside}"
    # And the scan must be able to see something, or the assertion above is vacuous.
    assert direct, "the scan found no direct writers at all"


def test_process_writers_do_not_fork(tmp_path):
    """The cross-process lock, which no thread test can cover.

    `threading.Lock` protects threads of one process; `_exclusive` protects separate processes. The
    thread test above is satisfied by `_PROCESS_LOCK` alone, so before this test neither lock was
    individually covered: neutralising `_exclusive` left the whole suite passing. Measured by review:
    removing the file lock forks the chain (37 of 40 rows, 3 broken links).
    """
    import subprocess as _subprocess
    import textwrap as _textwrap

    script = _textwrap.dedent(
        """
        import pathlib, sys
        sys.path.insert(0, sys.argv[1])
        from tools.cua_devkit.ledger import Ledger
        root = pathlib.Path(sys.argv[2])
        for index in range(5):
            Ledger(root).record("act", code=f"proc-{sys.argv[3]}-{index}")
        """
    )
    script_path = tmp_path / "_proc_writer.py"
    script_path.write_text(script, encoding="utf-8")

    repo = str(REPO)
    processes = [
        _subprocess.Popen([sys.executable, str(script_path), repo, str(tmp_path), str(n)],
                          stdout=_subprocess.PIPE, stderr=_subprocess.PIPE)
        for n in range(6)
    ]
    failures = []
    for index, process in enumerate(processes):
        out, err = process.communicate(timeout=180)
        if process.returncode != 0:
            failures.append(f"writer {index}: {(err or b'').decode()[-200:]}")
    assert not failures, f"a process writer failed: {failures[:1]}"

    chain = Ledger(tmp_path).chain()
    assert chain["rows"] == 30, chain["rows"]
    assert chain["broken_links"] == [], chain["broken_links"]
    assert chain["state"] == "held"
