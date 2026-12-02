# The devkit has no interlock: nothing refuses work outside it before it lands

**Reported from:** the systems orchestration office
**Owns:** `tools/cua_devkit/`
**Blocks:** verifying any session that runs concurrent acts

## Two defects, one cause

The kit can *audit* work that went outside it — `civilian-restore/probes/session_account.py` walks the
session day's files and names heredoc-authored files and `scratch-or-tool` rows. It cannot *stop*
anything, and the ledger it reads can itself be forked.

### 1. `Ledger.record()` has no lock

```python
prior = self.rows()                                     # read the tail
entry["prev_digest"] = prior[-1].get("digest") if prior else ""
with self.path.open("a", encoding="utf-8") as handle:    # append
```

Nothing between the read and the append is exclusive. Measured, on a real ledger — indices 76-78:

| index | kind | at (UTC) | `prev_digest` | `digest` |
|---|---|---|---|---|
| 76 | `act` `family-radio-open` | 08:16:51 | …fe72b13f | …110a8219 |
| 77 | `call` `write_file` | 08:19:34 | …110a8219 | …fad7246e |
| 78 | `call` `write_file` | 08:19:34 | …110a8219 | …60910750 |

Two rows, same second, same predecessor. `chain()` then reports `broken_links`, permanently, and every
later audit refuses the chain it is supposed to verify.

### 2. Nothing refuses an unattested mutating call

`Dispatch.call` runs `surface.guard(result)`, which gates a **URL a person is handed** — https plus
the family dual signature. It never gates the **act**. A `write_file` straight through a side door is
legal to `_inside` as long as the path is inside the root, so the kit cannot tell "carried by the kit"
from "performed beside it".

That is why an entire session of writes went through without ever being asked for a signature: the
dual signature gates surfaces, not documents, and the family's `_write_file` body is byte-identical to
the office's with no signature check in it.

## The fix, in two parts

**`ledger.py`** — one critical section around read+append, `msvcrt` on Windows and `fcntl` elsewhere
over a sibling `.lock`, with a bounded wait so a stuck writer refuses (`ledger-lock-timeout`) instead
of hanging. The new row also asserts the head it read is still the head, raising `ledger-head-moved`
rather than appending a competing row.

**`dispatch.py`** — a `MUTATING` set and `_attest()` (RETRACTED — see the note at the end) checked **before** the handler runs, with four
named refusals:

| refusal | when |
|---|---|
| `act-unattested` (RETRACTED — see the note at the end) | a mutating call carries no attestation |
| `act-attestation-stale` (RETRACTED — see the note at the end) | it names a kit digest that is not the loaded kit |
| `act-ledger-head-moved` (RETRACTED — see the note at the end) | it names a ledger head that has moved |
| `act-mutating-tool-unknown` | a writing handler is not declared in `MUTATING` |

## Why an attestation and not a signature

The original intent was "dual sign the calls". A signature proves who asked; the interlock answers
whether the kit performed the act. Signing every call is expensive and answers the wrong question, so
the dual signature stays on surfaces and on star records, where the family already requires it, and
the interlock carries a BLAKE3 attestation of the loaded kit plus the ledger head.

## Why both parts, together

The lock makes the head trustworthy. The interlock makes an unattested writer impossible. Landing one
without the other leaves the chain forkable — the lock prevents the fork, and only the interlock
prevents a writer that never took the lock.

## Acceptance

- `test_two_concurrent_writers_do_not_fork` — eight threads, one ledger, `broken_links == []`.
- `test_a_moved_head_is_refused_not_appended` — `ledger-head-moved`, and the ledger keeps its old head.
- `test_unattested_write_is_refused (RETRACTED — see the note at the end)` — `act-unattested` (RETRACTED — see the note at the end), and the file is not written.
- `test_stale_attestation_is_refused (RETRACTED — see the note at the end)` — `act-attestation-stale` (RETRACTED — see the note at the end).
- `test_reads_need_no_attestation (RETRACTED — see the note at the end)` — reads stay open, because blocking them pushes sessions to bare
  reads, which is the collision this exists to prevent.
- `python -m tools.cua_devkit.reproduce` still exits 0.

## Retraction — the interlock half was removed

The attestation design described above was measured decorative and removed before merge. `_attest()`, `kit_attestation()`, `kit_digest()`, the `CUA_DEVKIT_DIGEST` override and the refusals `act-unattested`, `act-attestation-stale`, `act-attestation-unconfigured` and `act-ledger-head-moved` are **not in the kit**. Three bypasses were measured: the factory
was callable by anyone, the digest was computable from readable files, and the environment
variable overrode it — so the only caller excluded was one that omitted the argument, which
was the production driver. What actually detects work that did not go through the kit is the
ledger: a carried act leaves a row and a bare write leaves none. The **locks** described in
the first half are real, tested, and shipped.
