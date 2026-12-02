"""Debian is a host. WSL is a transport. The two are never interchangeable.

Family rule (`AGENTS.md`, permanent fixture): WSL on the desktop is the transport to the physical
Debian machine, never a workspace, and WSL was never the restore target. A working Debian machine
exists again, so no project may replace it with WSL, and no project may report Debian work as done
because WSL answered.

The kit keeps that split in code:

* `transport()` names how the kit reaches the host. With WSL it runs `wsl.exe -d Debian` and the
  command runs on the Debian machine's own filesystem, never under `/mnt/<drive>`.
* `probe()` measures the fixture on the host — `secure-shell-game-store.service`, the Axis shell
  and the store's live status file — and returns named values, not a claim.
* `run()` refuses a path under `/mnt/` as `wsl-workspace-substitution`, refuses an unticketed act
  as `debian-act-not-ticketed`, and records `debian-host-unreachable` when the transport is gone
  instead of quietly falling back to a local command.
"""
from __future__ import annotations

import json
import pathlib
import subprocess

from .ledger import Ledger

DISTRO = "Debian"
SCHEMA = "popit.cua-devkit-debian/1"
RESTORE_TARGET = "the physical Debian machine"
TRANSPORT_RULE = ("WSL is the transport to the physical Debian machine, never a workspace; WSL was "
                  "never the restore target and never stands in for a working Debian machine")
WSL_FS = ("/mnt/",)


class Debian:
    def __init__(self, ledger: Ledger | None = None, distro: str = DISTRO) -> None:
        self.distro = distro
        self.ledger = ledger

    def _exec(self, command: str, timeout: int = 60) -> dict:
        try:
            proc = subprocess.run(["wsl.exe", "-d", self.distro, "-e", "sh", "-lc", command],
                                  capture_output=True, text=True, timeout=timeout,
                                  encoding="utf-8", errors="replace")
        except (OSError, subprocess.TimeoutExpired) as error:
            return {"exit": 127, "stdout": "", "stderr": f"transport-failed: {error}"}
        return {"exit": proc.returncode, "stdout": proc.stdout[-4000:], "stderr": proc.stderr[-2000:]}

    def transport(self) -> dict:
        row = self._exec("hostname; systemd-detect-virt 2>/dev/null || true")
        up = row["exit"] == 0 and bool(row["stdout"].strip())
        payload = {"schema": SCHEMA, "transport": f"wsl.exe -d {self.distro}", "reachable": up,
                   "hostname": (row["stdout"].strip().splitlines() or [""])[0] if up else "",
                   "restore_target": RESTORE_TARGET, "rule": TRANSPORT_RULE}
        if not up:
            payload["refusal"] = "debian-host-unreachable"
        return payload

    def probe(self) -> dict:
        command = ("systemctl is-active secure-shell-game-store; "
                   "systemctl is-active secure-shell-axis 2>/dev/null || true; "
                   "curl -s -m 3 -o /dev/null -w 'axis-http:%{http_code}\\n' http://127.0.0.1:8787/api/axis/state || true; "
                   "ls -d /var/lib/secure-shell 2>/dev/null || true; "
                   "cat /var/lib/secure-shell/game-store-status.json 2>/dev/null | head -c 1200")
        row = self._exec(command)
        lines = [line for line in row["stdout"].splitlines() if line.strip()]
        store = lines[0] if lines else ""
        axis_service = lines[1] if len(lines) > 1 else ""
        axis_http = next((line.split(":", 1)[1] for line in lines if line.startswith("axis-http:")), "")
        status = ""
        for line in lines:
            if line.lstrip().startswith("{"):
                status = line
                break
        payload = {"schema": SCHEMA, "at": row.get("at"), "transport": f"wsl.exe -d {self.distro}",
                   "store_service": store, "axis_service": axis_service,
                   "axis_http": axis_http, "status_row": status,
                   "restore_target": RESTORE_TARGET, "rule": TRANSPORT_RULE,
                   "refusals": []}
        if row["exit"] != 0 and not lines:
            payload["refusals"].append({"code": "debian-host-unreachable", "detail": row["stderr"][:300]})
        if store != "active":
            payload["refusals"].append({"code": "fixture-store-not-active", "detail": store or "unknown"})
        payload["state"] = "held" if not payload["refusals"] else "refused"
        if self.ledger:
            self.ledger.record("act", code="debian-probe", authority="non-authoritative",
                               store=store, axis=axis_http, state=payload["state"])
        return payload

    def run(self, command: str, *, ticket: str | None = None, cwd: str = "/srv/deadlock-classic") -> dict:
        payload = {"schema": SCHEMA, "command": command, "cwd": cwd, "ticket": ticket}
        if any(marker in cwd for marker in WSL_FS):
            payload.update({"state": "refused", "refusal": "wsl-workspace-substitution"})
            if self.ledger:
                self.ledger.record("refusal", code="wsl-workspace-substitution", authority="non-authoritative",
                                   detail=cwd)
            return payload
        if not ticket:
            payload.update({"state": "refused", "refusal": "debian-act-not-ticketed"})
            if self.ledger:
                self.ledger.record("refusal", code="debian-act-not-ticketed", authority="non-authoritative",
                                   command=command)
            return payload
        row = self._exec(f"cd {cwd} && {command}")
        payload.update({"state": "executed" if row["exit"] == 0 else "failed",
                        "exit": row["exit"], "stdout": row["stdout"], "stderr": row["stderr"],
                        "hostname": self.transport().get("hostname")})
        if self.ledger:
            self.ledger.record("act", code="debian-run", authority="non-authoritative",
                               ticket=ticket, exit=row["exit"])
        return payload
