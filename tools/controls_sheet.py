"""Write `ui/controls.css` from the pinned record, never by hand.

The sheet is a served file an app declares, so its bytes are what a signature covers. Rendering it
here means the record in `app_base.CONTROLS` is the one source: a change to the pin is a change to
the sheet, and a sheet edited by hand is `controls-sheet-stale` in the gate.

    python tools/controls_sheet.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app_base  # noqa: E402


def main() -> int:
    target = app_base.write_controls(ROOT / "ui")
    print(f"wrote {Path(target).name} from {app_base.CONTROLS['schema']} {app_base.controls_digest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
