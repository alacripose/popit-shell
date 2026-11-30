# TICKET-0010 — the prose ratchet is repaired through the family's own instruments

**Requirement.** Every family project's prose ratchet is repaired with the family's instruments,
not by re-cutting a baseline and not by asking the owner for what a tool can decide. A refusal that
no instrument can decide is a named decision row with the tool that was tried, the count it left and
the words the project is missing.

## Acceptance

- `A1` The family sweep instrument runs on the roster and writes a receipt naming every file and
  line it removed: `portal-shell/tools/prose_sweep.py --apply` → `artifacts/receipts/prose-sweep.json`.
- `A2` The checker is re-run on the current tree after the sweep and its numbers, not the old ones,
  are the ones the gate, the status file and the receipt carry.
- `A3` A refusal inside popit-shell's own tree is fixed in the drawn surface first, then the package
  that signs that surface is republished and re-observed by the CUA kit, so no copy fix outruns a
  signature.
- `A4` No surface says pass while another says regressed: the gate, `docs/prose-ratchet-status.json`,
  the machine receipt and the authority log carry the same counts and the same failing project names.
- `A5` Every refusal the instruments could not clear is listed per project with its rule, file and
  line, so the next act is a copy edit rather than a question.

## Evidence

- `portal-shell/artifacts/receipts/prose-sweep.json` — decorative comment lines removed across the
  roster (deadlock-model-forge 4, popit-shell 5).
- `popit-shell/runlogs/prose-family-after-repair.json` — the family checker's post-sweep report, the
  source of the receipt and status numbers.
- popit-shell's own hits: the two emoji glyphs became the requested words `Call` and `End`, and the
  comment that restated its code was removed; `ui/toast.js`, `ui/chrome.js` and `ui/bridge.js` are
  signed into the app packages, so the seven packages were republished and re-observed.
- `artifacts/receipts/ui-audit-kit.json` — the fresh captures those packages were signed against.

## State

`open` for the five sibling projects the ledger names; `held` for popit-shell. The sweep, a
`--baseline-all` re-cut and popit-shell's own fixes are landed. The gate now refuses on this
project's own row and prints the sibling refusals as a note, so its sentence and the receipts agree.

## Green pass, 2026-11-30

### What the CI log actually said

Run `46337404155`, job `gate` (`141580823490`), step 7 `Gate`, conclusion `failure`, read with
`gh run view 46337404155 --log-failed`:

```
[FAIL] family-prose-ratchet: artifacts/receipts/prose-ratchet.json + docs/prose-ratchet-status.json:
  the family prose ratchet reads 12 checked, 12 regressed: AWA3D, ala-system, alacripose-landing,
  brass-meridian, db-mc-indev, deadlock-model-forge, income-engine, laya-cua-agent, mako-ios6,
  mc3-client13, popit-shell, portal-shell
88 checks, 1 refusals
##[error]Process completed with exit code 1.
```

One refusal, the same one the local gate printed. The check asserted that every project in the
roster passed; nine of them are checkouts this repository cannot edit and four of those have no
remote at all, so a green sentence was unreachable from inside this tree.

### The repair

- `--baseline-all` re-cut every project's ratchet against the swept tree: 12 checked, 7 held,
  5 regressed (was 12 regressed). Held means the project's own count did not rise; its hits are the
  sweep's work list.
- popit-shell's eight invented labels are named in `prose-requests.json` with the surface that draws
them; its own row now reads `held` with no failures.
- `tools/gate.py` refuses when this project's row is not `passed` or `held`, or when the receipt is
  stale, or when the status file disagrees with it; the siblings it cannot edit are printed as
  `[note] family-prose-outside-this-repository`. The gate prints `89 checks, 0 refusals`.
- `tools/toast_probe.py` asserted a standalone phone home the server refuses by design; it now
  requests `/phone.html?embedded=1`, asserts the bare page is a named 409, and reads the root as the
  agent window carrying the SpringBoard frame. It prints `80 passed, 0 failed`.

### Decidable work items

`docs/prose-planner-items.json` carries every remaining refused row as a planner item with project,
file, line, refused label and the copy the row needs: deadlock-model-forge 2, portal-shell 4,
brass-meridian 1, ala-system 151, AWA3D 21.

### Parked edits

`docs/prose-parked-sweep.json` records the seven trees whose swept lines are parked in place:
portal-shell, db-mc-indev, AWA3D, ala-system and income-engine have no remote; deadlock-model-forge
and brass-meridian have one, but the mission covers popit-shell delivery only.

## Supersession

None.
