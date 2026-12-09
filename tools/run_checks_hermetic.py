"""Hermetic project checks: surface gate, 12 voices, live probe."""
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "vendor"))
sys.path.insert(0, str(ROOT / "runlogs" / "driver"))
import secure_client

SCRATCH = ROOT / "runlogs" / "hermetic" / "tmp"
SCRATCH.mkdir(parents=True, exist_ok=True)
TOUCH = ROOT / "runlogs" / "hermetic" / "touches.jsonl"
TOUCH.write_text("", encoding="utf-8")
SYSTEM_TEMP = os.environ.get("TEMP") or os.environ.get("TMP") or ""
HOOK = ROOT / "tools" / "hermetic"

PREFIX = (
    f'set "TEMP={SCRATCH}" && set "TMP={SCRATCH}" && set "TMPDIR={SCRATCH}" && '
    f'set "PYTHONPATH={ROOT}/vendor;{HOOK};{ROOT}" && set "PYTHONDONTWRITEBYTECODE=1" && '
    f'set "HERMETIC_TOUCH_LOG={TOUCH}" && set "HERMETIC_SYSTEM_TEMP={SYSTEM_TEMP}" && '
)

CHECKS = (
    ("surface gate", "tools/test_civilian_surface.py", 240),
    ("12 distinct voices", "tools/test_spectrogram_voice.py", 300),
    ("live probe", "tools/test_live_surface.py", 300),
)
failures = []
for label, script, timeout in CHECKS:
    answer = secure_client.shell(PREFIX + f"python {script}", str(ROOT), timeout_ms=timeout * 1000)
    payload = answer.get("result") or {}
    code = payload.get("exit")
    out = (payload.get("stdout") or "").strip()
    err = (payload.get("stderr") or "").strip()
    print(f"[{label}] exit={code}")
    if out:
        print(out[-600:])
    if err:
        print(err[-600:])
    if code != 0:
        failures.append(label)

lines = [line for line in TOUCH.read_text(encoding="utf-8").splitlines() if line.strip()]
touches = [json.loads(line) for line in lines]
print(f"AppData/Temp paths touched: {len(touches)}")
for row in touches:
    print("TOUCH", row.get("event"), row.get("path"))
if failures:
    print("FAILED", ", ".join(failures))
    raise SystemExit(1)
raise SystemExit(1 if touches else 0)
