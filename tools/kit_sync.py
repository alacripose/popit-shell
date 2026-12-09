from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.cua_devkit.debian import Debian
from tools.cua_devkit.ledger import Ledger

REMOTE = "/home/<user>/cua-devkit"
FILES = (
    "tools/cua_devkit/__init__.py",
    "tools/cua_devkit/debian.py",
    "tools/cua_devkit/ledger.py",
    "tools/cua_devkit/dispatch.py",
    "tools/cua_devkit/surface.py",
    "tools/cua_devkit/context.py",
    "tools/cua_devkit/toolcalls.py",
    "tools/cua_devkit/harness.py",
    "tools/cua_devkit/prose.py",
    "tools/kit_axis_act.py",
    "tools/kit_carry.py",
)


def remote_hashes(text: str) -> dict[str, str]:
    found = {}
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) == 2 and len(parts[0]) == 64:
            found[parts[1].lstrip("./")] = parts[0]
    return found


def carry():
    sys.path.insert(0, str(ROOT.parent / "civilian-restore" / "runlogs" / "driver"))
    import carrier
    return carrier


def main() -> int:
    local = {rel: hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()
             for rel in FILES if (ROOT / rel).is_file()}
    command = ("cd " + REMOTE + " && sha256sum " + " ".join(FILES) + " 2>/dev/null; "
               "echo ---; find . -maxdepth 3 -name '*.py' | sort | head -40")
    row = Debian(Ledger(ROOT))._exec(command)
    remote = remote_hashes(row.get("stdout") or "")
    drift = sorted(rel for rel, digest in local.items() if remote.get(rel) != digest)
    written = []
    if "--write" in sys.argv:
        carrier = carry()
        for rel in drift:
            put = carrier.put(f"{REMOTE}/{rel}", (ROOT / rel).read_text(encoding="utf-8"), "644")
            written.append({"file": rel, "exit": put.get("exit"), "stderr": put.get("stderr", "")[-160:]})
    print(json.dumps({"schema": "popit.cua-devkit-sync/1", "local": local, "remote": remote,
                      "drift": drift, "written": written, "exit": row.get("exit"),
                      "stderr": row.get("stderr")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
