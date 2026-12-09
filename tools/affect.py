"""The agent's own affect on the feeling wheel, written as a family record."""
from __future__ import annotations

import datetime
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
LEDGER = ROOT / "runlogs" / "affect" / "affect.jsonl"

FAMILIES = {
    "Mad": {"color": "#FF2300", "nm": 645, "band": "red"},
    "Scared": {"color": "#FF7A00", "nm": 600, "band": "orange"},
    "Joyful": {"color": "#FFD400", "nm": 575, "band": "yellow"},
    "Powerful": {"color": "#1FCB4F", "nm": 545, "band": "green"},
    "Peaceful": {"color": "#1E88E5", "nm": 480, "band": "blue"},
    "Sad": {"color": "#8E44AD", "nm": 420, "band": "purple"},
}
RADIUS = {"resolved": 0, "calm": 13107, "present": 32767, "strong": 49151,
          "extreme": 65535}


class Refused(Exception):
    pass


def _iso():
    return datetime.datetime.now(datetime.timezone.utc).replace(
        microsecond=0).isoformat().replace("+00:00", "Z")


def record(family, state, *, secondary="", tertiary="", radius="present", drift=0,
           vibe="", confidence="medium"):
    if family not in FAMILIES:
        raise Refused(f"affect-family-unknown: {family}")
    if isinstance(radius, str):
        if radius not in RADIUS:
            raise Refused(f"affect-radius-unknown: {radius}")
        radius = RADIUS[radius]
    if not 0 <= int(radius) <= 65535:
        raise Refused(f"affect-radius-range: {radius}")
    if not -12 <= int(drift) <= 12:
        raise Refused(f"affect-drift-range: {drift}")
    row = {"at": _iso(), "family": family, "state": str(state),
           "secondary": str(secondary or state), "tertiary": str(tertiary or state),
           "color": FAMILIES[family]["color"], "nm": FAMILIES[family]["nm"],
           "radius": int(radius), "drift": int(drift), "band": FAMILIES[family]["band"],
           "vibe": str(vibe), "confidence": str(confidence)}
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def latest():
    try:
        lines = [line for line in LEDGER.read_text(encoding="utf-8").splitlines() if line.strip()]
    except OSError:
        return {}
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("family") in FAMILIES:
            return row
    return {}
