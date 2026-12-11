"""Delete the files of the six refused apps. Run by the kit's `run_script`, never by hand.

It prints one JSON row per path so the kit receipt names what went.
"""
from __future__ import annotations

import json
import pathlib
import shutil

ROOT = pathlib.Path(__file__).resolve().parents[2]
FILES = [
    "ui/app-bodies/archive.html", "ui/app-bodies/evidence.html",
    "ui/app-bodies/misalignment.html", "ui/app-bodies/prose.html",
    "ui/app-bodies/refusal.html", "ui/bridge-toast.html",
    "ui/misalignment.svg", "tools/bridge_toast_package.py",
]
DIRS = ["bridge_toast"]
PACKAGES = ("archive", "evidence", "prose", "refusal", "misalignment", "bridge-toast", "ide", "mako")


def main() -> int:
    rows = []
    for name in FILES:
        path = ROOT / name
        if path.is_file():
            path.unlink()
            rows.append({"path": name, "removed": "file"})
        else:
            rows.append({"path": name, "removed": "absent"})
    for name in DIRS:
        path = ROOT / name
        if path.is_dir():
            shutil.rmtree(path)
            rows.append({"path": name, "removed": "dir"})
        else:
            rows.append({"path": name, "removed": "absent"})
    removed = 0
    hall = ROOT / "runlogs" / "toast" / "apps" / "packages"
    for app in PACKAGES:
        for path in sorted(hall.glob(f"app-{app}@*")):
            if path.is_dir():
                shutil.rmtree(path)
                removed += 1
    rows.append({"path": "runlogs/toast/apps/packages", "removed": f"{removed} package dirs"})
    print(json.dumps({"rows": rows}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
