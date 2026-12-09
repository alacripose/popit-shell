"""Third wiring pass: one canonical JSON form for the package-facts digest."""
from __future__ import annotations

import pathlib

HERE = pathlib.Path(__file__).resolve().parent
path = HERE / "popit_package_facts.py"
text = path.read_text(encoding="utf-8")
anchor = ("    facts[\"digest\"] = digest_bytes(json.dumps(body, sort_keys=True,\n"
          "                                             separators=(\",\", \":\")).encode(\"utf-8\"))")
replacement = ("    facts[\"digest\"] = digest_bytes(json.dumps(body, sort_keys=True,\n"
               "                                             separators=(\",\", \":\"),\n"
               "                                             ensure_ascii=False).encode(\"utf-8\"))")
if anchor not in text:
    if replacement in text:
        print("popit_package_facts.py: already applied")
    else:
        raise SystemExit("anchor-absent in popit_package_facts.py")
else:
    path.write_text(text.replace(anchor, replacement, 1), encoding="utf-8")
    print("popit_package_facts.py: patched")
