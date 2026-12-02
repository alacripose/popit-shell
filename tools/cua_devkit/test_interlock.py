"""Tests for the ledger lock and the dispatch interlock.

Run from the repository root:

    python -m pytest tools/cua_devkit/test_interlock.py -q

The kit's modules import each other **relatively** (`from . import surface`), so they are imported
here as package members. The first version of this file did `from dispatch import Dispatch` and could
not collect at all with `attempted relative import with no known parent package`.
"""
from __future__ import annotations

import importlib
import pathlib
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
    """The defect: read-then-append with no lock forked the chain on the first concurrent act."""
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


def test_unattested_write_is_refused(tmp_path):
    dispatch = Dispatch(tmp_path, Ledger(tmp_path))
    result = dispatch.call("write_file", {"path": "x.txt", "content": "hi"})
    assert result.get("refusal") == "act-unattested", result
    assert not (tmp_path / "x.txt").exists()


def test_stale_attestation_is_refused(tmp_path):
    dispatch = Dispatch(tmp_path, Ledger(tmp_path))
    result = dispatch.call("write_file", {"path": "x.txt", "content": "hi",
                                          "attestation": {"kit_digest": "blake3:old",
                                                          "ledger_head": ""}})
    assert result.get("refusal") in ("act-attestation-stale", "act-ledger-head-moved"), result


def test_reads_need_no_attestation(tmp_path):
    dispatch = Dispatch(tmp_path, Ledger(tmp_path))
    (tmp_path / "x.txt").write_text("hi", encoding="utf-8")
    assert dispatch.call("read_file", {"path": "x.txt"})["content"] == "hi"


def test_a_new_mutating_tool_must_be_declared():
    assert "write_file" in MUTATING
    assert "read_file" not in MUTATING
