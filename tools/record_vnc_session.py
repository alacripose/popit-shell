"""Record the VNC viewer session in the kit ledger.

Three rows: the surface class the family now uses for the Debian desktop, the x11vnc restart that put
a password on it, and the five-day `-nopw` period that is recorded as a collision rather than quietly
replaced by the fixed state.

    python tools/record_vnc_session.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.cua_devkit.ledger import Ledger  # noqa: E402

PROBE = Path("F:/Documents/civilian-restore/probes/debian-vnc-surface.json")
AUTHORITY = "F:/Documents/civilian-restore/logs/authority/2026-11-30-vnc-viewer-surface.jsonl"


def main() -> int:
    ledger = Ledger(ROOT)
    probe = json.loads(PROBE.read_text(encoding="utf-8")) if PROBE.is_file() else {}
    already = {row.get("code") for row in ledger.rows()}
    rows = [
        ("act", dict(code="debian-vnc-surface-held",
                     surface_class=probe.get("surface_class"),
                     host_process=probe.get("host_process"),
                     listeners=probe.get("host_listeners"),
                     viewer=probe.get("viewer"),
                     capture=probe.get("viewer_capture"),
                     probe_digest=probe.get("digest"))),
        ("collision", dict(code="vnc-unauthenticated-surface",
                           detail="x11vnc ran for 5 days 23 hours with -nopw on loopback; no "
                                  "credential was needed to attach to the desktop",
                           remedy="restarted with -rfbauth, still -localhost",
                           authority_row=AUTHORITY)),
        ("act", dict(code="x11vnc-restarted-with-rfbauth",
                     old_pid=1005, new_pid=3163241,
                     args="-display :0 -auth /home/<user>/.Xauthority -rfbport 5900 -localhost "
                          "-forever -shared -rfbauth /root/.vnc/view.pass -noxdamage")),
        ("act", dict(code="realvnc-viewer-connected",
                     viewer="RealVNC Viewer 7.15.1",
                     window="127.0.0.1::5900 (cua-driver:0) - RealVNC Viewer",
                     near_end="ssh.exe tunnel owned on 127.0.0.1:5900",
                     capture=(probe.get("viewer_capture") or {}).get("digest"))),
    ]
    written = []
    for kind, row in rows:
        if row["code"] in already:
            continue
        ledger.record(kind, authority="non-authoritative", **row)
        written.append(row["code"])
    print(json.dumps({"written": written, "head": ledger.chain()["head"],
                      "state": ledger.chain()["state"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
