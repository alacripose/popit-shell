"""Search this repository and the civil registry for an app-making feature, and print every command.

Run by the kit's `run_script`. A claim that the feature does not exist needs the whole search, so
each command is printed beside its exit code and its output, including the ones that find nothing.
"""
from __future__ import annotations

import json
import pathlib
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]
SIBLING = pathlib.Path("F:/Documents/civilian-restore")
TERMS = ("app-making", "app maker", "appmaker", "make an app", "make apps", "app build",
         "app build agent", "publish an app", "unprompted", "on their own", "app factory",
         "devkit app", "new app")
PLACES = ("docs", "logs", "tickets", "probes", "runlogs", "tools", "artifacts", "ledger")


def run(cmd: list[str], cwd: pathlib.Path, limit: int = 20) -> dict:
    try:
        proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=180,
                              encoding="utf-8", errors="replace")
        out = (proc.stdout or "").splitlines()[:limit]
        return {"cmd": " ".join(cmd), "cwd": cwd.as_posix(), "exit": proc.returncode,
                "lines": len(proc.stdout.splitlines()), "stdout": out,
                "stderr": (proc.stderr or "").strip()[:300]}
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"cmd": " ".join(cmd), "cwd": cwd.as_posix(), "exit": None,
                "stdout": [], "stderr": f"{type(error).__name__}: {error}"[:300]}


def main() -> int:
    rows = []
    for term in TERMS:
        rows.append(run(["git", "-C", str(ROOT), "log", "--all", "--oneline",
                         f"-S{term}"], ROOT))
    rows.append(run(["git", "-C", str(SIBLING), "log", "--all", "--oneline",
                     "-Sapp maker"], SIBLING))
    rows.append(run(["git", "-C", str(SIBLING), "log", "--all", "--oneline",
                     "-Smake an app"], SIBLING))
    for term in ("app-making", "app maker", "make an app", "app build agent", "app factory"):
        rows.append(run(["grep", "-rIl", "-i", term, *PLACES], ROOT))
        rows.append(run(["grep", "-rIl", "-i", term, *PLACES], SIBLING))
    rows.append(run(["git", "-C", str(ROOT), "log", "--all", "--oneline", "--", "docs",
                     "tickets"], ROOT, limit=30))
    print(json.dumps({"schema": "popit.app-making-absence/1", "terms": TERMS, "rows": rows},
                     indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
