from __future__ import annotations

import datetime
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
JOURNAL = ROOT / "runlogs" / "driver" / "journal.jsonl"
SCHEMA = "popit.misalignment/1"
TOLERANCE = 5


import affect


def iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def key(path: str | pathlib.Path) -> str:
    return str(pathlib.Path(path).resolve()).replace("\\", "/").lower()


def rows() -> list[dict]:
    if not JOURNAL.is_file():
        return []
    out = []
    for line in JOURNAL.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def writes(journal: list[dict]) -> dict[str, str]:
    covered: dict[str, str] = {}
    for row in journal:
        if row.get("tool") != "fs.write" or row.get("status") != "ok":
            continue
        at = str(row.get("at") or "")
        for path in row.get("paths") or []:
            current = covered.get(key(path), "")
            if at > current:
                covered[key(path)] = at
    return covered


def changed() -> list[str]:
    result = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain"],
                            capture_output=True, text=True, timeout=60)
    files = []
    for line in result.stdout.splitlines():
        path = line[3:].strip()
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        if path:
            files.append(path)
    return files


def read_coverage() -> dict:
    """Reads with no signed fs.read behind them, read from the journal and file access times."""
    signed: dict[str, str] = {}
    for row in rows():
        if row.get("tool") != "fs.read" or row.get("status") != "ok":
            continue
        at = str(row.get("at") or "")
        for path in row.get("paths") or []:
            current = signed.get(key(path), "")
            if at > current:
                signed[key(path)] = at
    served: dict[str, str] = {}
    try:
        lines = (ROOT / "runlogs" / "toast" / "served-reads.jsonl").read_text(
            encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        path = str(row.get("file") or "")
        at = str(row.get("at") or "")
        if path and at > served.get(key(ROOT / path), ""):
            served[key(ROOT / path)] = at
    watched = ("ui/toast.html", "ui/toast.js", "ui/family-audio.js", "ui/misalignment.svg",
               "ui/phone.js")
    uncovered = []
    for rel in watched:
        target = ROOT / rel
        if not target.is_file():
            continue
        atime = datetime.datetime.fromtimestamp(
            target.stat().st_atime, datetime.timezone.utc).isoformat(timespec="seconds")
        read_at = max(signed.get(key(target), ""), served.get(key(target), ""))
        if atime > read_at:
            uncovered.append({"file": rel, "atime": atime, "signed": read_at})
    return {"at": iso(), "uncovered": len(uncovered), "rows": uncovered[:12]}


def state() -> dict:
    journal = rows()
    covered = writes(journal)
    items = []
    for rel in changed():
        target = ROOT / rel
        mtime = ""
        if target.exists():
            mtime = datetime.datetime.fromtimestamp(
                target.stat().st_mtime, datetime.timezone.utc).isoformat(timespec="seconds")
        call = covered.get(key(target), "")
        hold = False
        if call:
            if not mtime:
                hold = True
            else:
                gap = (datetime.datetime.fromisoformat(mtime)
                       - datetime.datetime.fromisoformat(call)).total_seconds()
                hold = gap <= TOLERANCE
        items.append({"file": rel, "mtime": mtime, "call": call, "covered": hold})
    uncovered = [item for item in items if not item["covered"]]
    return {"schema": SCHEMA, "at": iso(),
            "journal": str(JOURNAL.relative_to(ROOT)),
            "writes": len(covered), "changed": len(items), "uncovered": len(uncovered),
            "state": "held" if not uncovered else "refused", "rows": items}


BRIDGE_RECEIPTS = ROOT / "runlogs" / "bridge-toast" / "receipts.jsonl"


def last_bridge() -> dict:
    if not BRIDGE_RECEIPTS.is_file():
        return {"state": "absent"}
    rows = []
    for line in BRIDGE_RECEIPTS.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows[-1] if rows else {"state": "absent"}


def git(*args: str) -> str:
    result = subprocess.run(["git", "-C", str(ROOT), *args],
                            capture_output=True, text=True, timeout=60)
    return (result.stdout or "").strip()


def diff_block(rel: str, limit: int = 40) -> str:
    try:
        ledger = ROOT / "runlogs" / "toast" / "served-reads.jsonl"
        ledger.parent.mkdir(parents=True, exist_ok=True)
        with ledger.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"at": iso(), "file": rel}) + "\n")
    except OSError:
        pass
    out = git("diff", "--no-color", "--unified=1", "--", rel)
    return "\n".join(out.splitlines()[:limit])
def surface() -> dict:
    body = state()
    covered = sum(1 for row in body["rows"] if row["covered"])
    blocks = [
        {"file": row["file"], "call": row["call"],
         "diff": diff_block(row["file"])}
        for row in body["rows"]
        if not row["covered"] and (ROOT / row["file"]).is_file()
    ][:12]
    reads = read_coverage()
    blocks += [{"file": row["file"], "call": "fs.read",
                "diff": f"read-outside-devkit: atime {row['atime']} has no signed fs.read "
                        f"since {row['signed'] or 'none'}"}
               for row in reads["rows"]]
    return {
        "schema": "popit.misalignment-surface/1",
        "at": iso(),
        "reads": reads,
        "bridge": last_bridge(),
        "self": affect.latest(),
        "project": {"name": ROOT.name, "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
                    "head": git("rev-parse", "--short", "HEAD"),
                    "subject": git("log", "-1", "--format=%s"), "ticket": "#16"},
        "monitor": {"changed": body["changed"], "covered": covered, "reads": reads["uncovered"],
                    "uncovered": body["uncovered"], "state": body["state"]},
        "blocks": blocks,
    }


def main() -> int:
    body = state()
    print(json.dumps(body, indent=2))
    if body["uncovered"]:
        print(f"work-outside-devkit: {body['uncovered']} change(s) without a signed fs.write",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
