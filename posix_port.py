"""Subprocess shapes that only Windows accepts.

`creationflags` raises on POSIX, and `wsl.exe` does not exist there. The desk's WSL hop is
the Windows client's surface; the host that carries the desk answers `unavailable()` with a
named refusal instead of a crash, so one process can serve the fleet from either machine.
"""

from __future__ import annotations

import os
import subprocess

WINDOWLESS = {"creationflags": 0x08000000} if os.name == "nt" else {}
POSIX = os.name != "nt"


def unavailable(module: str, *, binary: bool = False) -> subprocess.CompletedProcess:
    """The shape a caller expects when this host has no WSL transport to offer."""

    return subprocess.CompletedProcess(
        args=[module], returncode=1,
        stdout=b"" if binary else "", stderr=f"{module}: wsl-transport-is-the-windows-client",
    )
