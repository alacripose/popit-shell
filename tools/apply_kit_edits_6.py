"""Sixth wiring pass: the conduct star's evidence, and the session account's per-project scan."""
from __future__ import annotations

import pathlib

HERE = pathlib.Path(__file__).resolve().parent
SIBLING = pathlib.Path("F:/Documents/civilian-restore")


def patch(path: pathlib.Path, edits: list[tuple[str, str]]) -> None:
    text = path.read_text(encoding="utf-8")
    for anchor, replacement in edits:
        if anchor in text:
            text = text.replace(anchor, replacement, 1)
        elif replacement in text:
            print(f"{path.name}: already applied")
        else:
            raise SystemExit(f"anchor-absent in {path.name}: {anchor[:70]!r}")
    path.write_text(text, encoding="utf-8")
    print(f"{path.name}: patched")


patch(HERE / "axis_star_presentation.py", [
    ("    if admission and json.loads(admission.read_text(encoding=\"utf-8\")).get(\"state\") == \"held\":",
     "    conduct = pathlib.Path(\"F:/Documents/civilian-restore/AGENTS.md\")\n"
     "    if conduct.is_file():\n"
     "        line = next((row.strip() for row in conduct.read_text(encoding=\"utf-8\").splitlines()\n"
     "                     if \"must be carried out through the attested\" in row), \"\")\n"
     "        if line:\n"
     "            readings.append({\"token\": \"prose_kind obligation\",\n"
     "                             \"evidence\": {\"file\": conduct.as_posix(),\n"
     "                                          \"line\": line[:200],\n"
     "                                          \"file_digest\": digest(conduct)}})\n"
     "    if admission and json.loads(admission.read_text(encoding=\"utf-8\")).get(\"state\") == \"held\":"),
])

patch(SIBLING / "probes" / "session_account.py", [
    ("    external = sorted({name for row in rows if row[\"path\"].endswith((\".py\", \".sh\"))\n"
     "                       for name in EXTERNAL if name in (ROOT / row[\"path\"]).read_text(encoding=\"utf-8\",\n"
     "                                                                                        errors=\"replace\")\n"
     "                       if row[\"project\"] == ROOT.name})",
     "    found = set()\n"
     "    for row in rows:\n"
     "        if not row[\"path\"].endswith((\".py\", \".sh\")):\n"
     "            continue\n"
     "        base = ROOT if row[\"project\"] == ROOT.name else POPIT\n"
     "        try:\n"
     "            text = (base / row[\"path\"]).read_text(encoding=\"utf-8\", errors=\"replace\")\n"
     "        except OSError:\n"
     "            continue\n"
     "        found.update(name for name in EXTERNAL if name in text)\n"
     "    external = sorted(found)"),
])
