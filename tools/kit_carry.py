from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.cua_devkit.debian import Debian
from tools.cua_devkit.ledger import Ledger


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: python tools/kit_carry.py <ticket> [command]")
        return 2
    ticket = sys.argv[1]
    command = sys.argv[2] if len(sys.argv) > 2 else "hostname"
    result = Debian(Ledger(ROOT)).run(command, ticket=ticket)
    print(json.dumps(result, indent=2)[-4000:])
    return 0 if result.get("state") == "executed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
