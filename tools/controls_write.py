#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app_base


def main() -> int:
    target = app_base.write_controls(ROOT / "ui")
    print(target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
