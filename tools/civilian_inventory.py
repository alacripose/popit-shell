import collections
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import civilian_scope

rows = list(civilian_scope.ITEMS)
counts = collections.Counter(str(row.get("status")) for row in rows)
print("count", len(rows))
print("keys", sorted(rows[0]) if rows else [])
print("statuses", dict(sorted(counts.items())))
for row in rows:
    print("|".join(str(row.get(key, "")) for key in ("id", "group", "status", "title")))
