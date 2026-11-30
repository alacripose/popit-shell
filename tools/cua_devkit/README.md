# CUA development kit

A small, testable answer to the failure recorded in
`docs/family evidence/The screenshot shows an AI coding agent interface where unparsed tool….md`:
a harness that scraped tool calls out of free text rendered a raw `[{"type":"json","value":{...}}]`
frame and its stray closing brace as Thought/Run prose instead of executing or refusing them,
reasoning text bled into command strings, inline `python -c` probes collided with the payload, and
popit-shell `runlogs/` envelope frames leaking into context taught the model the wrong wire format.

| module | responsibility |
|---|---|
| `toolcalls.py` | native calls only: fenced `tool` blocks holding `{"tool": ..., "args": {...}}`, checked against `TOOLS`; named refusals `tool-call-leaked-json`, `tool-call-stray-brace`, `tool-call-malformed`, `tool-call-invalid`, `tool-unknown`, `inline-probe-refused`. `legacy_parse()` keeps the failing scrape so the reproduction can show it. |
| `context.py` | `strip_frames()` / `sanitize_log()` remove envelope frames and receipt rows before text enters context; `guard_command()` refuses a frame or an interpreter one-liner inside a shell command; `PROTOCOL` is the one line telling the model which protocol it speaks. |
| `dispatch.py` | executes only validated calls, sandboxed to one root; probes run as script files through `run_script`; there is no `python -c` door. |
| `harness.py` | `kit_turn()`/`render()` produce THOUGHT / REFUSED / RUN / PROSE; `legacy_turn()`/`render_legacy()` are the pre-fix renderer. |
| `reproduce.py` | runs five fixtures through both paths and writes the evidence. |

## The family project setup baseline

`setup_baseline.py` reads `app_base.PROJECT_SETUP` — the `popit.project-setup/1` record every app
package is built against — rather than copying it, and pins the digest the kit was built against.
A record that moved under the kit is the named refusal `project-setup-stale`; a missing field is
`project-setup-field-empty:<names>`; an unreadable authority is `project-setup-unreadable:<error>`.
The reproduction's `project-setup` check holds only when the record reads back with all eight
fields and the pinned `blake3:` digest.

## Reproduce

```sh
python -m tools.cua_devkit.reproduce
```

Exit 0 means every pre-fix symptom reproduced and every post-fix assertion held. Evidence is written
to `artifacts/cua-devkit/before.log`, `after.log` and `verdict.json`; `run.log` is the captured
program output.

## Fixtures

`fixtures/` holds the inputs the evidence file photographed: a leaked `{"type":"json"}` frame with a
stray brace, thinking text carrying a command, an inline `python -c` probe plus a bulk
`text.replace(` edit, a malformed JSON call, and a runlog line carrying an envelope frame.

## Limits

The kit is a library, not the Freebuff runtime: it proves the parsing, refusal, dispatch and context
boundary that the evidence file names, and it cannot change how an outer harness renders its own
blocks. Wiring `kit_turn` in place of a scrape is the change an outer harness has to make.
