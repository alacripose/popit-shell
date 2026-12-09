"""Debian is a host. WSL is a transport. The two are never interchangeable.

Family rule (`AGENTS.md`, permanent fixture): WSL on the desktop is the transport to the physical
Debian machine, never a workspace, and WSL was never the restore target. A working Debian machine
exists again, so no project may replace it with WSL, and no project may report Debian work as done
because WSL answered.

The kit keeps that split in code:

* `_shell()` carries every act through the family's secure driver: a `popit-call` call posts an
  Ed25519 envelope plus an Ed25519 signature and a blake3 digest of the canonical body over TLS on
  the family certificate (`runlogs/driver/secure_loop.py`). The kit never runs a command itself and
  never speaks plain http to the driver. On the desktop the same call rides the repo's existing ssh
  carrier (`debian_view._ssh`); on the machine it is a local process.
* `probe()` measures the fixture and the screen on the host, through that driver, and refuses
  `probe-reached-wsl-not-debian` when the far side answers as a WSL guest.
* `run()` refuses a path under `/mnt/` as `wsl-workspace-substitution`, refuses an unticketed act
  as `debian-act-not-ticketed`, and carries the ticket with the act it authorised.
* `capture()` takes the machine's own screen through a ticketed act and writes the PNG under
  `runlogs/`, returning the ticket, the driver task id, the digest and the sha256.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import pathlib
import shlex
import subprocess

from .ledger import Ledger

DISTRO = "Debian"
SCHEMA = "popit.cua-devkit-debian/1"
RESTORE_TARGET = "the physical Debian machine"
TRANSPORT_RULE = ("WSL is the transport to the physical Debian machine, never a workspace; WSL was "
                  "never the restore target and never stands in for a working Debian machine")
WSL_FS = ("/mnt/",)
GUEST_VIRTS = ("wsl", "docker", "lxc", "podman", "systemd-nspawn")
SCREEN = "/tmp/cua-devkit-screen.png"
CAPTURE_USER = "alacrity"
# The signed driver client is installed on the machine as one neutral command name.
CALL = os.environ.get("POPIT_CALL_COMMAND") or "popit-call"


def _transport(remote: str, timeout: int = 60):
    """The repo's own path to the host: `debian_view._ssh` (wsl.exe carrying an ssh)."""
    import debian_view  # popit-shell module; the one transport every other tool already uses

    return debian_view._ssh(remote, timeout=timeout)


def on_the_machine() -> bool:
    """True when this process already runs on a Linux host, so no ssh carrier is needed."""
    if os.name == "nt":
        return False
    return os.path.isdir("/run/systemd/system")


def euid() -> int:
    return os.geteuid() if hasattr(os, "geteuid") else 0


class Debian:
    def __init__(self, ledger: Ledger | None = None, distro: str = DISTRO,
                 local: bool | None = None) -> None:
        self.distro = distro
        self.ledger = ledger
        self.local = on_the_machine() if local is None else local
        self.calls: list[dict] = []

    def _name(self) -> str:
        where = "local process" if self.local else f"{self.distro} via debian_view._ssh"
        return f"signed TLS driver over {where}"

    def _as_user(self) -> str:
        """Reach the session's X display.

        Every act already runs as the driver's user, so `runuser` is the wrong shape: it refuses
        when the caller is not root and silently emptied the resolution line. The cookie is named
        by the session user's own home, which root can read and the session owner owns.
        """
        return ('env DISPLAY=:0 XAUTHORITY="$(getent passwd '
                f'{CAPTURE_USER} | cut -d: -f6)/.Xauthority"')

    def _driver(self, tool: str, args: dict, timeout: int = 60) -> dict:
        """One signed TLS call to the machine's driver; the answer carries task id and digests."""
        payload = json.dumps(args, ensure_ascii=False)
        try:
            if self.local:
                proc = subprocess.run([CALL, tool, payload], capture_output=True, text=True,
                                      timeout=timeout, encoding="utf-8", errors="replace")
                text, code = proc.stdout or "", proc.returncode
            else:
                remote = f"{CALL} {tool} {shlex.quote(payload)}"
                proc = _transport(remote, timeout=timeout)
                text, code = getattr(proc, "stdout", "") or "", getattr(proc, "returncode", 127)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            return {"status": "refused", "code": "driver-unreachable",
                    "detail": f"{type(error).__name__}: {error}"[:300]}
        body: dict
        try:
            body = json.loads(text.strip().splitlines()[-1]) if text.strip() else {}
        except (ValueError, IndexError):
            return {"status": "refused", "code": "driver-body",
                    "detail": text[:300] or f"empty answer (exit {code})"}
        body.setdefault("status", "ok" if code == 0 else "failed")
        self.calls.append({key: body.get(key) for key in
                           ("task_id", "status", "tls", "caller_fingerprint", "call_digest", "code")})
        return body

    def _shell(self, command: str, timeout: int = 60, cwd: str | None = None) -> dict:
        args: dict = {"command": command, "timeout_ms": int(timeout * 1000)}
        if cwd:
            args["cwd"] = cwd
        answer = self._driver("shell.exec", args, timeout=timeout + 30)
        result = answer.get("result") or {}
        if answer.get("status") not in ("ok", "failed"):
            return {"exit": 127, "stdout": "", "tls": answer.get("tls"),
                    "task_id": answer.get("task_id"),
                    "stderr": f"{answer.get('code') or 'driver-refused'}: "
                              f"{answer.get('detail') or ''}"[:300]}
        return {"exit": int(result.get("exit", 1)), "stdout": result.get("stdout") or "",
                "stderr": result.get("stderr") or "", "tls": answer.get("tls"),
                "task_id": answer.get("task_id"), "call_digest": answer.get("call_digest")}

    def _exec(self, command: str, timeout: int = 60) -> dict:
        row = self._shell(command, timeout=timeout)
        return {**row, "stdout": (row["stdout"] or "")[-4000:],
                "stderr": (row["stderr"] or "")[-2000:]}

    def _bytes(self, path: str) -> bytes:
        """Read back a file the act produced: directly on the machine, over the carrier otherwise."""
        if self.local:
            return pathlib.Path(path).read_bytes()
        row = _transport(f"base64 -w0 {path}", timeout=180)
        return base64.b64decode(getattr(row, "stdout", "") or b"")

    def transport(self) -> dict:
        row = self._exec("hostname; systemd-detect-virt 2>/dev/null || true; "
                         "ls -d /mnt/wslg 2>/dev/null || true")
        lines = [line.strip() for line in (row["stdout"] or "").splitlines() if line.strip()]
        hostname = lines[0] if lines else ""
        virt = lines[1] if len(lines) > 1 else ""
        guest = virt in GUEST_VIRTS or any(line.startswith("/mnt/wslg") for line in lines)
        up = row["exit"] == 0 and bool(hostname) and virt != ""
        payload = {"schema": SCHEMA, "transport": self._name(),
                   "mode": "local" if self.local else "carried",
                   "reachable": up, "hostname": hostname, "virt": virt,
                   "driver_task": row.get("task_id"), "tls": row.get("tls"),
                   "restore_target": RESTORE_TARGET, "rule": TRANSPORT_RULE}
        if not up:
            payload["refusal"] = row.get("stderr") or "debian-host-unreachable"
        elif guest:
            payload["refusal"] = "probe-reached-wsl-not-debian"
            if self.ledger:
                self.ledger.record("refusal", code="probe-reached-wsl-not-debian",
                                   authority="non-authoritative", hostname=hostname, virt=virt)
        return payload

    def probe(self) -> dict:
        """Measure the machine: fixture services, the Axis, and the screen's own facts."""
        command = ("hostname; systemd-detect-virt 2>/dev/null; "
                   "systemctl is-active secure-shell-game-store 2>/dev/null; "
                   "systemctl is-active secure-shell-axis 2>/dev/null; "
                   "curl -s -m 3 -o /dev/null -w 'axis-http:%{http_code}\\n' "
                   "http://127.0.0.1:8787/api/axis/state || true; "
                   "ls -d /var/lib/secure-shell 2>/dev/null || true; "
                   f"{self._as_user()} xdpyinfo 2>/dev/null "
                   "| grep -E 'dimensions' | head -1; "
                   "ls -d /tmp/.X11-unix/X0 2>/dev/null || true; "
                   "pgrep -x lxqt-session >/dev/null 2>&1 && echo surface:lxqt; "
                   "pgrep -x lxqt-panel >/dev/null 2>&1 && echo panel:lxqt; "
                   "cat /var/lib/secure-shell/game-store-status.json 2>/dev/null | head -c 1200")
        row = self._exec(command, timeout=90)
        lines = [line.strip() for line in (row["stdout"] or "").splitlines() if line.strip()]
        hostname = lines[0] if lines else ""
        virt = lines[1] if len(lines) > 1 else ""
        payload = {"schema": SCHEMA, "at": None, "transport": self._name(),
                   "virt": virt, "hostname": hostname, "store_service": "", "axis_service": "",
                   "axis_http": "", "status_row": "", "display": "", "resolution": "", "surface": "",
                   "driver_task": row.get("task_id"), "tls": row.get("tls"),
                   "restore_target": RESTORE_TARGET, "rule": TRANSPORT_RULE, "refusals": []}
        if virt in GUEST_VIRTS:
            payload["refusals"].append({"code": "probe-reached-wsl-not-debian",
                                        "detail": f"machine answered as {virt}"})
        for line in lines[2:]:
            if line.startswith("axis-http:"):
                payload["axis_http"] = line.split(":", 1)[1]
            elif line.startswith("dimensions:"):
                payload["resolution"] = line
            elif line.startswith("surface:"):
                payload["surface"] = line.split(":", 1)[1]
            elif line.startswith("/tmp/.X11-unix/X0"):
                payload["display"] = ":0"
            elif line.lstrip().startswith("{"):
                payload["status_row"] = line
            elif payload["store_service"] == "":
                payload["store_service"] = line
            elif payload["axis_service"] == "":
                payload["axis_service"] = line
        if payload["store_service"] != "active":
            payload["refusals"].append({"code": "fixture-store-not-active",
                                        "detail": payload["store_service"] or "unknown"})
        if payload["display"] != ":0":
            payload["refusals"].append({"code": "host-display-absent",
                                        "detail": payload["display"] or "no X0 socket"})
        if payload["axis_http"] != "200":
            payload["refusals"].append({"code": "axis-not-answering",
                                        "detail": payload["axis_http"] or "no answer"})
        payload["state"] = "held" if not payload["refusals"] else "refused"
        if self.ledger:
            self.ledger.record("act", code="debian-probe", authority="non-authoritative",
                               virt=virt, axis=payload["axis_http"], state=payload["state"])
        return payload

    def run(self, command: str, *, ticket: str | None = None, cwd: str | None = None) -> dict:
        payload = {"schema": SCHEMA, "command": command, "cwd": cwd, "ticket": ticket}
        if cwd and any(marker in cwd for marker in WSL_FS):
            payload.update({"state": "refused", "refusal": "wsl-workspace-substitution"})
            if self.ledger:
                self.ledger.record("refusal", code="wsl-workspace-substitution",
                                   authority="non-authoritative", detail=cwd)
            return payload
        if not ticket:
            payload.update({"state": "refused", "refusal": "debian-act-not-ticketed"})
            if self.ledger:
                self.ledger.record("refusal", code="debian-act-not-ticketed",
                                   authority="non-authoritative", command=command)
            return payload
        reach = self.transport()
        if reach.get("refusal"):
            payload.update({"state": "refused", "refusal": reach["refusal"],
                            "hostname": reach.get("hostname"), "virt": reach.get("virt")})
            return payload
        row = self._shell(command, timeout=180, cwd=cwd)
        payload.update({"state": "executed" if row["exit"] == 0 else "failed",
                        "exit": row["exit"], "stdout": row["stdout"], "stderr": row["stderr"],
                        "hostname": reach.get("hostname"), "virt": reach.get("virt"),
                        "driver_task": row.get("task_id"), "tls": row.get("tls"),
                        "call_digest": row.get("call_digest")})
        if self.ledger:
            self.ledger.record("act", code="debian-run", authority="non-authoritative",
                               ticket=ticket, task=row.get("task_id"),
                               tls=row.get("tls"), exit=row["exit"])
        return payload

    def capture(self, ticket: str | None = None, *, root: str | pathlib.Path | None = None,
                dest: str | None = None) -> dict:
        """Take the machine's own screen through a ticketed act, under `runlogs/`."""
        if not ticket:
            return {"schema": SCHEMA, "state": "refused", "refusal": "debian-act-not-ticketed"}
        command = (f"{self._as_user()} import -window root {SCREEN} && "
                   f"identify {SCREEN} && sha256sum {SCREEN} && chmod 644 {SCREEN}")
        run = self.run(command, ticket=ticket)
        if run.get("state") != "executed":
            return {"schema": SCHEMA, "state": "refused",
                    "refusal": run.get("refusal") or "capture-failed", "ticket": ticket,
                    "stdout": run.get("stdout", ""), "stderr": run.get("stderr", ""),
                    "driver_task": run.get("driver_task")}
        try:
            data = self._bytes(SCREEN)
        except (OSError, RuntimeError) as error:
            return {"schema": SCHEMA, "state": "refused", "refusal": "capture-read-failed",
                    "ticket": ticket, "stderr": str(error)[:300]}
        base = pathlib.Path(root) if root else pathlib.Path(__file__).resolve().parents[2]
        target = pathlib.Path(dest) if dest else base / "runlogs" / "cua-devkit" / "kit-screen.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return {"schema": SCHEMA, "state": "held", "ticket": ticket,
                "path": target.as_posix(), "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "identify": next((line for line in (run.get("stdout") or "").splitlines()
                                  if " PNG " in line), ""),
                "hostname": run.get("hostname"), "virt": run.get("virt"),
                "driver_task": run.get("driver_task"), "tls": run.get("tls"),
                "call_digest": run.get("call_digest")}


__all__ = ["Debian", "SCHEMA", "TRANSPORT_RULE"]
