"""Execute validated dev-kit calls inside one workspace root.

Only the calls `toolcalls.TOOLS` declares reach this module, and every path is resolved inside the
root the kit was started with. Probes run as script files through `run_script`; there is no
`python -c` door here, by construction.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

MAX_OUTPUT = 2000


class Dispatch:
    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.receipts: list[dict] = []

    def _inside(self, raw: str) -> Path:
        path = (self.root / raw).resolve() if not Path(raw).is_absolute() else Path(raw).resolve()
        if path != self.root and self.root not in path.parents:
            raise ValueError(f"path-refused: {raw} is outside {self.root}")
        return path

    def call(self, name: str, args: dict) -> dict:
        handler = getattr(self, f"_{name}", None)
        if handler is None:
            raise ValueError(f"tool-unknown: {name}")
        result = handler(args)
        self.receipts.append({"tool": name, "args": args, "result": result})
        return result

    def _read_file(self, args: dict) -> dict:
        path = self._inside(args["path"])
        return {"path": str(path), "content": path.read_text(encoding="utf-8", errors="replace")}

    def _write_file(self, args: dict) -> dict:
        path = self._inside(args["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(args["content"], encoding="utf-8")
        return {"path": str(path), "bytes": len(args["content"].encode("utf-8"))}

    def _list_dir(self, args: dict) -> dict:
        path = self._inside(args["path"])
        return {"entries": sorted(entry.name for entry in path.iterdir())}

    def _search(self, args: dict) -> dict:
        pattern = args["pattern"]
        hits = []
        for path in sorted(self.root.rglob("*")):
            if not path.is_file() or path.stat().st_size > 400_000:
                continue
            try:
                for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    if pattern in line:
                        hits.append(f"{path.relative_to(self.root)}:{number}")
                        break
            except OSError:
                continue
            if len(hits) >= 20:
                break
        return {"pattern": pattern, "hits": hits}

    def _run_script(self, args: dict) -> dict:
        path = self._inside(args["path"])
        if path.suffix.lower() not in (".py", ".sh", ".ps1"):
            raise ValueError("script-required: run_script takes a script file path")
        if path.suffix.lower() == ".py":
            command = [sys.executable, str(path)]
        elif path.suffix.lower() == ".sh":
            command = ["bash", str(path)]
        else:
            command = ["powershell.exe", "-NoProfile", "-File", str(path)]
        proc = subprocess.run(command, capture_output=True, text=True, timeout=120,
                              cwd=str(self.root), encoding="utf-8", errors="replace")
        return {"path": str(path), "exit": proc.returncode,
                "stdout": proc.stdout[-MAX_OUTPUT:], "stderr": proc.stderr[-MAX_OUTPUT:]}

    def _done(self, args: dict) -> dict:
        return {"done": True}
