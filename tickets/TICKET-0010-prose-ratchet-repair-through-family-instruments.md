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

`open`. The sweep and popit-shell's own fixes are landed; the family ratchet stays red for the
refusals A5 lists, and the gate refuses on every host until they are repaired.

## Supersession

None.
