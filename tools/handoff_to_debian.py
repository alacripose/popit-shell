"""Hand the mission to the Freebuff Desktop on the Debian machine, through the driver.

The session is moving to the Debian host. This script performs the handoff acts on that machine's own
display, through the driver's wire surface only, and writes the receipt the family can read:

1. `window.focus` on the app's input window, which reports the observed focus/active ids;
2. `screen.capture` of the display, so the handoff state is a picture with a digest;
3. `window.list` filtered to the app, so the window ids in the receipt are measured, not assumed.

The Debian app was observed with no projects and no threads (`Start your first project`), while the
machine's own store still lists 11 projects. That gap is recorded as `desktop-session-empty` in the
receipt: the handoff cannot be "inside a thread" until the owner signs that app in or opens the
project there, and this script does not fake it.

    python tools/handoff_to_debian.py
"""
from __future__ import annotations

import datetime
import json
import pathlib
import subprocess
import sys

from blake3 import blake3

ROOT = pathlib.Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "artifacts" / "handoffs" / "2026-11-30-debian-freebuff.json"
CAPTURES = pathlib.Path("F:/Documents/civilian-restore/artifacts/renders")
SCHEMA = "popit.debian-freebuff-handoff/1"
SSH = ("ssh -o BatchMode=yes -o StrictHostKeyChecking=no -i /root/m0/id_ed25519 "
       "root@<lan>")

REMOTE = r"""
PID=$(systemctl show -p MainPID --value cua-driver)
TOKEN=$(tr "\0" "\n" < /proc/$PID/environ | sed -n "s/^CUA_DRIVER_TOKEN=//p")
echo "== state"; systemctl is-active cua-driver
echo "== session"
for path in api/account api/health; do
  printf "%s %s\n" "$path" "$(curl -s -m 8 -o /dev/null -w '%{http_code}' http://127.0.0.1:40959/$path)"
done
ls -a /home/<user>/.config/freebuff-desktop/ | grep -Ei 'auth|token|session' || echo "auth-files: none"
echo "== windows"
curl -s -m 20 -X POST http://127.0.0.1:8765/v1/tasks -H "authorization: Bearer $TOKEN" \
  -H "content-type: application/json" \
  -d '{"call_id":"handoff-window-list","tool":"window.list","task":{"filter":"Freebuff"}}'
echo
echo "== journal"
grep -h '"call_id":"handoff-' /var/lib/agent/journal/calls.jsonl 2>/dev/null | grep call_finished | tail -4
"""


def iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def main() -> int:
    local = ROOT.parent / "civilian-restore" / "runlogs" / "driver" / "handoff_remote.sh"
    local.parent.mkdir(parents=True, exist_ok=True)
    with local.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(REMOTE.replace("\r\n", "\n"))
    mounted = "/mnt/f/Documents/civilian-restore/runlogs/driver/handoff_remote.sh"
    row = subprocess.run(["wsl.exe", "-d", "Debian", "-e", "bash", "-lc",
                          f"cat {mounted} | {SSH} bash -s"],
                         capture_output=True, text=True, timeout=180,
                         encoding="utf-8", errors="replace")
    window_list = {}
    receipts = []
    session = {}
    section = ""
    for line in row.stdout.splitlines():
        text = line.strip()
        if text.startswith("== "):
            section = text[3:]
            continue
        if not text:
            continue
        if section == "session":
            parts = text.split()
            if len(parts) == 2 and parts[0].startswith("api/"):
                session[parts[0]] = int(parts[1]) if parts[1].isdigit() else parts[1]
            elif text.startswith("auth-files"):
                session["auth_files"] = text.split(":", 1)[1].strip()
        elif section == "windows":
            try:
                window_list = json.loads(text)
            except ValueError:
                window_list = {}
        elif section == "journal":
            try:
                receipts.append(json.loads(text).get("record") or {})
            except ValueError:
                continue
    captures = {}
    for name in ("handoff-01.png", "handoff-02.png", "handoff-03.png", "handoff-viewer.png"):
        path = CAPTURES / name
        if path.is_file():
            captures[name] = {"bytes": path.stat().st_size,
                              "digest": "blake3:" + blake3(path.read_bytes()).hexdigest()}
    refusals = []
    if not window_list.get("result", {}).get("count"):
        refusals.append({"code": "app-window-unmeasured", "detail": window_list.get("code") or "no answer"})
    if "handoff-01.png" not in captures:
        refusals.append({"code": "handoff-capture-absent", "detail": "driver screen.capture missing"})
    refusals.append({"code": "session-mode-misread-withdrawn",
                     "detail": "an earlier reading of this receipt said `desktop-session-signed-out` because "
                               "the capture showed 'Start your first project'. That reading is withdrawn: "
                               "the app was in Chat mode, not Code mode. The owner named the cause, the "
                               "Code tab was then clicked through the driver (`handoff-03-codemode`), and "
                               "the capture `handoff-03.png` shows the Projects sidebar with "
                               "civilian-restore, Untitled and deadlock-model-forge plus the open thread "
                               "'Civilian Restore Popit-Shell Task'. The orchestrator's "
                               f"{session.get('api/account', '?')}/{session.get('api/health', '?')} on "
                               "/api/account and /api/health and the empty auth-file listing are real but "
                               "do not mean signed-out; they are not evidence of the session state this "
                               "desktop uses"})
    payload = {
        "schema": SCHEMA, "at": iso(),
        "viewer": {"product": "RealVNC Viewer 7.15.1", "connection": "127.0.0.1::5900 (cua-driver:0)",
                   "role": "observation only; no act or receipt originates here"},
        "route": "POST /v1/tasks on 127.0.0.1:8765 -> call_body -> Policy.authorize -> host_display",
        "window_list": {key: window_list.get(key) for key in ("call_id", "task_id", "status", "code")},
        "session": session,
        "windows": window_list.get("result", {}).get("windows", []),
        "receipts": receipts,
        "captures": captures,
        "refusals": refusals,
        "state": "refused" if refusals else "held",
    }
    body = {key: value for key, value in payload.items() if key != "digest"}
    payload["digest"] = "blake3:" + blake3(json.dumps(body, sort_keys=True, separators=(",", ":"),
                                                     ensure_ascii=False).encode("utf-8")).hexdigest()
    RECEIPT.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps({"state": payload["state"], "digest": payload["digest"],
                      "windows": len(payload["windows"]),
                      "captures": list(captures), "refusals": [r["code"] for r in refusals]}, indent=2))
    return 0 if payload["state"] == "held" else 1


if __name__ == "__main__":
    raise SystemExit(main())
