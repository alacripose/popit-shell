"""Carry this pass's work through the kit's door, under one ticket.

The owner named the collision: the edits, reads and shell acts of this pass ran beside the kit.
The register says the act stays unrun, so this probe does not defend the hand writes — it carries
the same bytes again as kit calls, so the ledger names a `write_file` with a digest and a byte
count for every file that changed, a `run_script` for every act the kit can only perform as a
script, and a `debian_run` for every read of the Debian machine.

    python probes/2026-12-11-carry-through-kit.py

Kept, never deleted: it is the record of the re-carried pass.
"""
from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.cua_devkit.dispatch import Dispatch  # noqa: E402  (the kit is opened from its root)

TICKET = "c0ffee20261211"
TARGETS = (
    "app_package.py", "toast.py", "ui/phone.js", "ui/app-bodies/store.html",
    "ui/app-store.js", "tools/window_audit.py", "tools/render_probe.py",
    "tools/app_store.py", "runlogs/toast/apps/apps.json",
    "tools/cua_devkit/dispatch.py", "probes/2026-12-11-work-outside-devkit-record.py",
)
HELPERS = (
    "probes/kit/delete-removed-apps.py",
    "probes/kit/measure-windows.py",
    "probes/kit/app-making-absence.py",
)
RECEIPT = "artifacts/receipts/kit-carry-2026-12-11.json"
DEBIAN_READS = (
    ("store document", "cat /srv/popit-shell/docs/app-store.json"),
    ("package registry", "cat /srv/popit-shell/apps.json"),
    ("subscriptions", "cat /srv/popit-shell/store-subscriptions.json 2>/dev/null || echo absent"),
    ("store units", "systemctl list-unit-files --no-pager | grep -i store || echo no-store-unit"),
    ("driver client", "command -v popit-call || echo no-popit-call"),
)


def main() -> int:
    kit = Dispatch(ROOT)
    carried = []
    for name in TARGETS:
        try:
            held = kit.call("read_file", {"path": name})
            result = kit.call("write_file", {"path": name, "content": held["content"],
                                             "ticket": TICKET})
            carried.append({"path": name, "bytes": result.get("bytes"),
                            "digest": result.get("digest"), "state": "carried"})
        except (ValueError, OSError, KeyError) as error:
            carried.append({"path": name, "state": "refused", "detail": str(error)[:300]})
    scripts = {}
    for name in HELPERS:
        try:
            scripts[name] = kit.call("run_script", {"path": name})
        except (ValueError, OSError, KeyError) as error:
            scripts[name] = {"error": str(error)[:300]}
    debian = {}
    for label, command in DEBIAN_READS:
        try:
            debian[label] = kit.call("debian_run", {"command": command, "ticket": TICKET,
                                                    "cwd": "/srv/popit-shell"})
        except (ValueError, OSError, KeyError) as error:
            debian[label] = {"error": str(error)[:300]}
    summary = {"schema": "popit.kit-carry/1", "ticket": TICKET, "carried": carried,
               "scripts": {name: (row.get("exit"), (row.get("stdout") or "")[-4000:])
                           for name, row in scripts.items()},
               "debian": debian}
    kit.call("write_file", {"path": RECEIPT,
                            "content": json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
                            "ticket": TICKET})
    print(json.dumps({"ticket": TICKET, "carried": len(carried), "receipt": RECEIPT,
                      "script_exits": {name: row.get("exit") for name, row in scripts.items()},
                      "debian_states": {k: v.get("state") for k, v in debian.items()}},
                     indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
