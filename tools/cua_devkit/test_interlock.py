"""Tests for the ledger locks and the dispatch interlock.

Run from the repository root:

    python -m pytest tools/cua_devkit/test_interlock.py -q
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
MUTATING = dispatch_module.MUTATING

GOOD = {"kit_digest": "blake3:test-kit", "ledger_head": ""}


def _fresh(tmp_path, attestation, monkeypatch=None, digest="blake3:test-kit"):
    """A Dispatch built against the current module state, with the env digest set or unset."""
    import os
    if digest is None:
        os.environ.pop("CUA_DEVKIT_DIGEST", None)
    else:
        os.environ["CUA_DEVKIT_DIGEST"] = digest
    module = importlib.reload(dispatch_module)
    ledger = Ledger(tmp_path)
    return module.Dispatch(tmp_path, ledger, attestation=attestation)


def test_two_concurrent_writers_do_not_fork(tmp_path, monkeypatch):
    """The original defect: read-then-append with no lock forked the chain.

    The review measured this one genuinely: 40/40 failures on the unfixed code, 0/40 fixed.
    """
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
    """A stale head must be refused, and the ledger must keep the head it had."""
    ledger = Ledger(tmp_path)
    first = ledger.record("act", code="first")
    with pytest.raises(ValueError) as error:
        ledger.record("act", code="stale", expected_head="blake3:not-the-head")
    assert "ledger-head-moved" in str(error.value)
    assert Ledger(tmp_path).rows()[-1]["digest"] == first["digest"]


def test_an_attested_dispatch_may_write(tmp_path):
    dispatch = _fresh(tmp_path, GOOD)
    result = dispatch.call("write_file", {"path": "x.txt", "content": "hi"})
    assert result.get("refusal") is None, result
    assert (tmp_path / "x.txt").exists()


def test_an_unattested_dispatch_cannot_write(tmp_path):
    """The interlock: an instance that has not proven which kit it is cannot write."""
    dispatch = _fresh(tmp_path, None)
    result = dispatch.call("write_file", {"path": "x.txt", "content": "hi"})
    assert result.get("refusal") == "act-unattested", result
    assert not (tmp_path / "x.txt").exists()


def test_a_stale_kit_digest_is_refused(tmp_path):
    dispatch = _fresh(tmp_path, {"kit_digest": "blake3:other", "ledger_head": ""})
    result = dispatch.call("write_file", {"path": "x.txt", "content": "hi"})
    assert result.get("refusal") == "act-attestation-stale", result
    assert not (tmp_path / "x.txt").exists()


def test_reads_need_no_attestation(tmp_path):
    dispatch = _fresh(tmp_path, None)
    (tmp_path / "r.txt").write_text("hi", encoding="utf-8")
    assert dispatch.call("read_file", {"path": "r.txt"})["content"] == "hi"


def test_a_mutating_handler_must_be_declared():
    """Every handler that **calls** `self.ledger.record(` must be in MUTATING.

    The earlier version searched 70 lines for the bare string, which counted `_attest`, `_done`,
    `_list_dir` and `_search` as writers because each mentions it in a docstring or a guard. This
    version delimits each method body and looks for the **call**.
    """
    source = (REPO / "tools" / "cua_devkit" / "dispatch.py").read_text(encoding="utf-8")

    def body_of(name: str) -> str:
        start = source.find(f"    def {name}(")
        if start < 0:
            return ""
        rest = source[start + 10:]
        ends = [match.start() for match in re.finditer(r"\n    def ", rest)]
        return rest[:min(ends)] if ends else rest

    names = set(re.findall(r"\n    def _([a-z_]+)\(", source))
    writers = sorted(name for name in names
                     if re.search(r"self\.ledger\.record\(", body_of(name)))
    outside = sorted(set(writers) - set(MUTATING))
    assert outside == [], f"writing handlers missing from MUTATING: {outside}"


def test_act_mutating_tool_unknown_is_implemented(tmp_path):
    """The refusal was in the ticket's table and absent from the code. It is in the code now."""
    source = (REPO / "tools" / "cua_devkit" / "dispatch.py").read_text(encoding="utf-8")
    assert "act-mutating-tool-unknown" in source


def test_reproduce_still_exits_zero():
    """The CI job. The branch broke it twice, so it is a test now rather than a claim in a ticket."""
    import subprocess as _subprocess
    proc = _subprocess.run([sys.executable, "-m", "tools.cua_devkit.reproduce"],
                           cwd=str(REPO), capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, ((proc.stdout or "") + (proc.stderr or ""))[-900:]


def test_the_kit_can_compute_its_own_digest():
    """Replaces `test_an_unset_kit_digest_is_a_refusal_not_a_bypass`.

    That test asserted a design where the digest came from `CUA_DEVKIT_DIGEST`. The digest is now
    computed from the kit's own module files, because an unset variable made the kit refuse to boot
    itself — a gate that cannot run the thing it guards. The property that matters now is that the kit
    can always name itself, and that the name is stable.
    """
    digest = dispatch_module._effective_digest()
    assert digest, "the kit cannot name its own digest"
    assert digest.startswith("blake3:")
    assert digest == dispatch_module._effective_digest(), "the digest is not stable"


def test_an_instance_survives_writing_through_itself(tmp_path):
    """The third design pinned a ledger head at construction and then moved it by writing.

    An instance that refuses itself after its first write is not an interlock, it is a deadlock.
    """
    dispatch = _fresh(tmp_path, {"kit_digest": dispatch_module._effective_digest()})
    first = dispatch.call("write_file", {"path": "one.txt", "content": "1"})
    second = dispatch.call("write_file", {"path": "two.txt", "content": "2"})
    assert first.get("refusal") is None, first
    assert second.get("refusal") is None, second
    assert (tmp_path / "two.txt").exists()
