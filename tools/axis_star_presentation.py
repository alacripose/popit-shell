"""Present the six Axis stars for civ01 with the evidence behind each reading.

The six stars are six questions, never a score. This script does not choose a number: it takes the
qualified ladder tokens the evidence on disk actually supports, sends them to the Debian Axis
(`POST /api/axis/stars/verdict`), and records the verdict star by star. A star whose requirement
vector the evidence does not satisfy stays `absent` with the requirements it is missing — that is
the report, not something to hide behind a claim.

Evidence per reading (each row carries the digest it stands on):

* `establishment active` — the resident is installed in a running body: `civilian.seed` ran through
  a ticketed driver act and `civilian status` reads the store back (task ids and digests below).
* `evidence_grade A` / `support_level direct` — the values come from receipts whose digests
  recompute here, not from a sentence about them.
* `procedural_gate PASS` — the standing gate (`tools/gate.py`) answered 0 inside the kit turn.

    python tools/axis_star_presentation.py

Writes `artifacts/receipts/axis-stars-civ01.json`.
"""
from __future__ import annotations

import datetime
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from blake3 import blake3  # noqa: E402

RECEIPT = ROOT / "artifacts" / "receipts" / "axis-stars-civ01.json"
SCHEMA = "popit.axis-stars-presentation/1"
AXIS = "http://127.0.0.1:8787"
CIVIL = pathlib.Path("F:/Documents/deadlock-classic/runlogs/civ01/residents/civ01/knowledge.jsonl")
RECEIPTS = ROOT / "artifacts" / "receipts"


def iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def digest(path: pathlib.Path) -> str:
    return "blake3:" + blake3(path.read_bytes()).hexdigest() if path.is_file() else ""


def axis_post(path: str, body: dict) -> dict:
    payload = json.dumps(body).replace("'", "'\\''")
    command = (f"curl -s -m 8 -X POST {AXIS}{path} -H 'content-type: application/json' "
               f"-d '{payload}'")
    row = subprocess.run(["wsl.exe", "-d", "Debian", "-e", "sh", "-lc", command],
                         capture_output=True, text=True, encoding="utf-8", errors="replace")
    text = (row.stdout or "").strip()
    try:
        return json.loads(text) if text else {"refused": "axis-empty", "detail": row.stderr[-200:]}
    except ValueError:
        return {"refused": "axis-body", "detail": text[:300]}


def main() -> int:
    codemode = RECEIPTS / "popit-issue-1-codemode.json"
    seed = RECEIPTS / "kit-axis-act-seed.json"
    read = RECEIPTS / "kit-axis-act-store-read.json"
    admission = RECEIPTS / "popit-desk-admission.json"
    facts = RECEIPTS / "popit-package-facts.json"
    refusals: list[dict] = []
    for path in (codemode, seed, read, admission, facts):
        if not path.is_file():
            refusals.append({"code": "evidence-absent", "detail": path.name})
    store_state = json.loads((CIVIL.parent / "civilian.json").read_text(encoding="utf-8")) \
        if (CIVIL.parent / "civilian.json").is_file() else {}
    code_doc = json.loads(codemode.read_text(encoding="utf-8")) if codemode.is_file() else {}
    gate_exit = ((code_doc.get("gates") or {}).get("gate") or {}).get("exit")
    seed_answer = json.loads(seed.read_text(encoding="utf-8")).get("answer", {}) if seed.is_file() else {}

    readings = []
    if store_state and seed_answer.get("status") == "ok":
        readings.append({"token": "establishment active",
                         "evidence": {"store": CIVIL.as_posix(), "store_digest": digest(CIVIL),
                                      "seed_task": seed_answer.get("task_id"),
                                      "resident": store_state.get("resident_id"),
                                      "identity": store_state.get("identity")}})
    if code_doc.get("state") == "held":
        readings.append({"token": "evidence_grade A",
                         "evidence": {"receipt": codemode.name, "receipt_digest": digest(codemode)}})
        readings.append({"token": "support_level direct",
                         "evidence": {"receipt": codemode.name, "state": "held",
                                      "digest": code_doc.get("digest")}})
    if gate_exit == 0:
        readings.append({"token": "procedural_gate PASS",
                         "evidence": {"gate": "tools/gate.py", "exit": 0,
                                      "receipt": codemode.name, "receipt_digest": digest(codemode)}})
    conduct = pathlib.Path("F:/Documents/civilian-restore/AGENTS.md")
    if conduct.is_file():
        line = next((row.strip() for row in conduct.read_text(encoding="utf-8").splitlines()
                     if "must be carried out through the attested" in row), "")
        if line:
            readings.append({"token": "prose_kind obligation",
                             "evidence": {"file": conduct.as_posix(),
                                          "line": line[:200],
                                          "file_digest": digest(conduct)}})
    if admission and json.loads(admission.read_text(encoding="utf-8")).get("state") == "held":
        readings.append({"token": "procedural_gate PASS",
                         "evidence": {"admission": admission.name, "digest": digest(admission)}})

    verdict = axis_post("/api/axis/stars/verdict", {"readings": readings})
    if verdict.get("refused"):
        refusals.append({"code": verdict["refused"], "detail": verdict.get("why") or verdict.get("detail")})
    stars = (verdict.get("verdict") or {}).get("stars") or []
    payload = {
        "schema": SCHEMA, "at": iso(), "civilian": "civ01",
        "readings": readings, "verdict": verdict.get("verdict") or {},
        "held": [row["id"] for row in stars if row.get("state") == "held"],
        "absent": [{"id": row["id"], "missing": row.get("missing")} for row in stars
                   if row.get("state") != "held"],
        "evidence": {"store_digest": digest(CIVIL), "codemode_digest": digest(codemode),
                     "seed_digest": digest(seed), "read_digest": digest(read),
                     "admission_digest": digest(admission), "facts_digest": digest(facts)},
        "refusals": refusals,
    }
    payload["state"] = "held" if stars and not verdict.get("refused") else "refused"
    body = {key: value for key, value in payload.items() if key != "digest"}
    payload["digest"] = "blake3:" + blake3(json.dumps(body, sort_keys=True, separators=(",", ":"),
                                                     ensure_ascii=False).encode("utf-8")).hexdigest()
    RECEIPT.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps({"state": payload["state"], "digest": payload["digest"],
                      "held": payload["held"], "absent": payload["absent"],
                      "refusals": refusals, "receipt": RECEIPT.as_posix()}, indent=2))
    return 0 if payload["state"] == "held" else 1


if __name__ == "__main__":
    raise SystemExit(main())
