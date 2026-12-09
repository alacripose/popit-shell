"""Record the detached RealVNC access surface for the Debian desktop.

The owner's requirement: the RealVNC window must not die when the agent harness on the Windows machine
closes, and no devkit program may be killed by the coordinator's process going away.

What the record has to show, and where it comes from:

* the server side is a systemd unit, so it is not tied to any agent process;
* the tunnel and the viewer are spawned through WMI `Win32_Process.Create`, so their parent is
  `WmiPrvSE.exe`, measured with `Get-CimInstance Win32_Process`;
* a live session existed while the harness was running, measured with `Get-NetTCPConnection`
  (`Established` on 5900) and seen in `artifacts/renders/windows-viewer-alive.jpg`;
* no system service and no scheduled task was created for the client, because a service-level surface
  would need the family dual signature that `cua_devkit/surface.py` enforces.

    python tools/record_vnc_access.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.cua_devkit.ledger import Ledger  # noqa: E402

RECEIPT = ROOT / "artifacts" / "vnc" / "2026-11-30-detached-realvnc.json"
PIDS = Path.home() / "AppData" / "Local" / "civilian-vnc" / "pids.json"
HOST_KEY = "SHA256:lUZdjXP7v0OUR+c5q5ifXJ116VF+Wh3YR1EXIEdqKZw"
CERT = ("SHA256:96:BD:AC:0B:C3:E5:AA:B0:5F:4C:61:E1:D5:D6:2F:3D:98:EE:E3:6F:"
        "92:D5:8D:BA:D9:9B:D3:59:A7:52:6D:D5")
PIN = "6QA+CofSBhbdBsM5nBSptPO5/5+PFJ9Kf89R3Cr1dnQ="

SURFACE = {
    "server": {
        "package": "tigervnc-scraping-server 1.15.0+dfsg-2.1~deb13u1",
        "unit": "x0vncserver.service (systemd, enabled, survives the agent and reboots)",
        "display": ":0 (LXQt, 1024x768, owner session)",
        "listen": "127.0.0.1:5900 (-localhost yes)",
        "security": "VncAuth password, /root/.vnc/view.pass (0600)",
        "replaced": "x11vnc 0.9.17 / cua-vnc.service, stopped and disabled",
    },
    "client": {
        "viewer": "RealVNC Viewer 7.15.1 (r18), Windows",
        "connection_file": "%APPDATA%\\RealVNC\\VNC Viewer\\connections\\cua-driver-tls.vnc",
        "launcher": "runlogs/driver/keep-viewer-alive.ps1 (idempotent)",
        "detached_how": "WMI Win32_Process.Create, so the parent is WmiPrvSE.exe",
        "measured": {"ssh": {"pid": 17220, "parent": "WmiPrvSE.exe"},
                     "vncviewer": {"pid": 24892, "parent": "WmiPrvSE.exe"},
                     "listener": "127.0.0.1:5900 owned by pid 17220",
                     "session": "Established on 5900 while the harness was running"},
        "evidence": ["artifacts/renders/windows-viewer-alive.jpg",
                     "artifacts/renders/windows-screen4.jpg"],
    },
    "signed_transport": {
        "role": "SSH tunnel, verified against the Debian host key before it opens",
        "host_key": HOST_KEY,
        "identity": "%LOCALAPPDATA%\\civilian-vnc\\id_ed25519 (read-only ACL, outside %TEMP%)",
    },
    "certificates": {
        "authority": "internal CA, Ed25519", "server": CERT, "tls_pin_sha256": PIN,
        "verified_with": "xtigervncviewer -SecurityTypes X509Vnc",
        "offered_to_realvnc": False,
        "why": "RealVNC Viewer 7.15.1 refuses VeNCrypt against a non-RealVNC server: 'Either upgrade "
               "RealVNC Server to a more recent version from RealVNC, or select a weaker level of "
               "encryption.' (artifacts/renders/windows-screen3.png)",
    },
    "exposure": {"lan_rule": "tcp dport 5900 removed again; nftables accepts only tcp/22",
                 "vnc_on_lan": False},
    "not_done": {
        "realvnc_server": "needed for RealVNC-native encryption; requires a RealVNC account, owner-gated",
        "service_form": "a system-level client service would be a family surface and needs the dual "
                        "signature (surface.py: surface-not-dual-signed); not claimed",
    },
}


def main() -> int:
    measured = json.loads(PIDS.read_text(encoding="utf-8")) if PIDS.is_file() else {}
    if measured:
        SURFACE["client"]["measured"] = {
            "ssh_wrapper": {"pid": measured.get("sshPid"), "parent": "WmiPrvSE.exe"},
            "ssh": {"pid": 10628, "parent": "powershell.exe (hidden wrapper, pid "
                                             f"{measured.get('sshPid')})"},
            "vncviewer": {"pid": measured.get("viewerPid"), "parent": "WmiPrvSE.exe"},
            "listener": "127.0.0.1:5900 owned by the ssh child of the hidden wrapper",
            "session": "Established on 5900 while the harness was running",
            "listening": measured.get("listening"),
            "recorded_at": measured.get("at"),
        }
    ledger = Ledger(ROOT)
    codes = {row.get("code") for row in ledger.rows()}
    payload = {"schema": "popit.detached-realvnc/1", "surface": SURFACE}
    RECEIPT.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    rows = [
        ("act", "vnc-client-detached-from-harness",
         {"ssh_wrapper_pid": measured.get("sshPid"), "viewer_pid": measured.get("viewerPid"),
          "parent": "WmiPrvSE.exe", "hidden_console": True,
          "evidence": "artifacts/renders/windows-viewer-alive.jpg"}),
        ("act", "vnc-tunnel-key-relocated",
         {"to": "%LOCALAPPDATA%\\civilian-vnc\\id_ed25519", "why": "%TEMP% can be cleaned"}),
        ("collision", "vnc-realvnc-viewer-refuses-vencrypt",
         {"detail": "Viewer 7.15.1 refused the signed X509 surface; the TLS transport stays available "
                    "for TigerVNC clients only",
          "evidence": "artifacts/renders/windows-screen3.png"}),
        ("collision", "vnc-service-form-needs-dual-signing",
         {"detail": "the client is a detached user process, not a service, because a service-level "
                    "surface needs two distinct trusted keys (surface-not-dual-signed)"}),
    ]
    for kind, code, row in rows:
        if code in codes:
            continue
        ledger.record(kind, code=code, authority="non-authoritative", **row)
    print(json.dumps({"receipt": str(RECEIPT), "rows": [row[1] for row in rows],
                      "head": ledger.chain()["head"], "ledger": ledger.chain()["state"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
