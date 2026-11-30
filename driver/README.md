# driver

The turn boundary the screenshot evidence asked for, and the signed call path it runs over.

- `driver_turn.py` — one turn: `assemble_context` sanitises runlogs, `toolcalls.parse` reads native
  `tool` blocks, `_refuse_frames_in_calls` refuses a frame or interpreter one-liner hidden in
  validated-looking arguments, validated calls dispatch through the kit's sandboxed `Dispatch`, and
  `_assert_clean` refuses the turn if a frame or `python -c` reaches content, commands, context or
  receipts. Reasoning stays in its own channel. The kit is read from `tools/cua_devkit` beside this
  file, or from `CUA_KIT` when a machine keeps it elsewhere.
- `secure_client.py` — the client for the TLS loop. It refuses `envelope-frame-in-command` and
  `inline-probe-refused` before sending and strips envelope frames from `stdout`/`stderr`, keeping
  the raw bytes beside them.
- `find_path.py` — the file lookup `repair_rows.py` runs as a script file; the old interpreter
  one-liner built from character codes is gone.
- `test_envelope_tls.py` — the CI gate for the call path: a loopback HTTPS server admits an
  ed25519 envelope, verifies the blake3 digest of the call, and refuses a tampered digest, a
  replayed nonce and plain HTTP. Keys and the certificate are generated in the run's temp folder;
  nothing signing-related is committed.

The kit's reproduction (`python -m tools.cua_devkit.reproduce`) runs this entry itself, so a
regression in `driver_turn.py` fails that job rather than a copy of it.
