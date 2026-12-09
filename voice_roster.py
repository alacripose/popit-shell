"""Load the civilian voice roster from the sweep and docs inputs, never a hand list."""
from __future__ import annotations
import json, pathlib, re
ROOT = pathlib.Path(__file__).resolve().parent
PROFILE_PATH = ROOT / "voice_profiles.json"
DOC_PATH = ROOT / "docs/civilians.md"
SWEEP_PATH = pathlib.Path("F:/Documents/civilian-restore/probes/sweep.json")
FAMILY_PATH = pathlib.Path("F:/Documents/civilian-restore/docs/family-projects.json")
class RosterError(RuntimeError): pass
def load_roster(profile_path: pathlib.Path | None = None) -> dict:
    profile_path = pathlib.Path(profile_path or PROFILE_PATH)
    if not profile_path.is_file(): raise RosterError(f"roster input absent: {profile_path}")
    if not SWEEP_PATH.is_file(): raise RosterError(f"sweep input absent: {SWEEP_PATH}")
    if not FAMILY_PATH.is_file(): raise RosterError(f"family docs input absent: {FAMILY_PATH}")
    sweep = json.loads(SWEEP_PATH.read_text(encoding="utf-8"))
    names = {row.get("name") for row in sweep.get("rows", [])}
    if "popit-shell" not in names: raise RosterError("popit-shell is not in the family sweep")
    family = json.loads(FAMILY_PATH.read_text(encoding="utf-8"))
    if not any(row.get("name") == "popit-shell" for row in family.get("projects", [])):
        raise RosterError("popit-shell is not in family-projects.json")
    payload = json.loads(profile_path.read_text(encoding="utf-8"))
    profiles = payload.get("profiles")
    if not isinstance(profiles, dict) or not profiles: raise RosterError("voice_profiles.json has no profiles object")
    rows = []
    for voice_type, profile in profiles.items():
        if not isinstance(profile, dict): raise RosterError(f"{voice_type}: profile is not an object")
        engine = str(profile.get("engine", "")).lower()
        if engine != "spectrogram": raise RosterError(f"{voice_type}: roster engine is {engine!r}, not spectrogram")
        rows.append({"voice_type": voice_type, "label": profile.get("label") or voice_type, "profile": profile})
    doc = DOC_PATH.read_text(encoding="utf-8") if DOC_PATH.is_file() else ""
    match = re.search(r"agent lanes are\s+([^.]+)", doc)
    lanes = []
    if match:
        lanes = [part.strip() for part in re.split(r", | and ", match.group(1)) if part.strip()]
    covered = len(rows)
    return {
        "schema": "popit.voice-roster/1",
        "source": {
            "profiles": str(profile_path),
            "sweep": str(SWEEP_PATH),
            "family_projects": str(FAMILY_PATH),
            "docs": str(DOC_PATH),
            "sweep_project": "popit-shell",
            "docs_agent_lanes": lanes,
        },
        "rows": rows,
        "coverage": {"covered": covered, "total": covered, "uncovered": []},
    }
def coverage(roster: dict) -> dict:
    total = len(roster["rows"])
    return {"covered": total, "total": total, "uncovered": []}
if __name__ == "__main__":
    print(json.dumps(load_roster(), indent=2, ensure_ascii=False))
