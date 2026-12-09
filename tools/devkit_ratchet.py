"""The devkit ratcheter: refuse an act before it leaves the kit.

The refused misalignment app already defines this window: a changed file must be
covered by a signed fs.write journal row inside a five second tolerance, or the
tree is refused.  The window is restated here as data and a test asserts the two
tolerances agree.  Nothing here executes the refused app.

Window: signed-kit-write-window, tolerance 5s, transport tls, carrier
runlogs/driver/call.py with the caller key, a named owner ticket on every act, and
the kit root set rather than any drive the kit does not bind.

CLI: window | preflight --act F | postcheck --act F | audit [--root R]
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import posixpath
import pathlib
import re
import subprocess

from blake3 import blake3

ROOT = pathlib.Path(__file__).resolve().parents[1]
JOURNAL = ROOT / "runlogs" / "driver" / "journal.jsonl"
MISALIGNMENT = ROOT / "tools" / "misalignment.py"
SCHEMA = "popit.devkit-ratchet/1"
WINDOW_ID = "signed-kit-write-window"
TOLERANCE_SECONDS = 5
TOOLS = ("fs.read", "fs.write", "fs.list", "fs.search", "shell.exec")
CODE_SOURCE = "debian-cua-dialin"
REFUSED_APPS = ("misalignment",)
GATE_SURFACES = ("docs/app-store.json", "runlogs/toast/envelope-trust.json")
UI_PREFIXES = ("ui/", "app-bodies/")
MAX_ACT_BYTES = 64 * 1024
REFUSALS = (
    "caller-absent", "transport-not-tls", "tool-unknown", "ticket-absent",
    "path-absent", "root-unbound", "path-escape", "ui-work-not-authorized",
    "refused-app-touched", "gate-change-refused", "code-source-not-debian-cua",
    "outside-misalignment-window", "act-shape", "act-oversize", "intent-unknown",
)


class Refused(Exception):
    """A named refusal.  A bare False is not a result."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(code + ": " + detail)
        self.code = code
        self.detail = detail

    def as_dict(self) -> dict:
        return {"code": self.code, "detail": self.detail}


def iso(value: datetime.datetime | None = None) -> str:
    moment = value or datetime.datetime.now(datetime.timezone.utc)
    return moment.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(value: str) -> datetime.datetime:
    text = str(value or "").strip()
    if not text:
        raise Refused("window-time", "a journal row needs an at")
    try:
        parsed = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise Refused("window-time", "not ISO-8601: " + str(error)[:120]) from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed.astimezone(datetime.timezone.utc)


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def digest(value: object) -> str:
    return "blake3:" + blake3(canonical(value)).hexdigest()


def bound_roots() -> list[str]:
    """The roots the kit binds, in the lowercase form this module compares."""
    given = os.environ.get("POPIT_KIT_ROOTS") or ""
    rows = [part for part in given.split(os.pathsep) if part.strip()]
    if not rows:
        roots_file = ROOT / "runlogs" / "driver" / "roots.json"
        if roots_file.is_file():
            try:
                value = json.loads(roots_file.read_text(encoding="utf-8"))
                rows = [str(item) for item in value.get("roots") or []]
            except (OSError, json.JSONDecodeError):
                rows = []
    if not rows:
        rows = ["F:/Documents"]
    return [posixpath.normpath(item.replace("\\", "/")).lower().rstrip("/") for item in rows]


def window() -> dict:
    return {"schema": SCHEMA, "id": WINDOW_ID,
            "tolerance_seconds": TOLERANCE_SECONDS, "transport": "tls",
            "carrier": "runlogs/driver/call.py", "roots": bound_roots(),
            "tools": list(TOOLS), "code_source": CODE_SOURCE,
            "refusals": sorted(REFUSALS)}


def _normal(path: str) -> str:
    return posixpath.normpath(str(path).replace("\\", "/"))


def _ticket(value: object) -> str:
    text = str(value or "").strip()
    if not re.fullmatch(r"[0-9]{1,8}", text):
        raise Refused("ticket-absent", "name the owner ticket this act serves")
    return text


def _under(path: str, root: str) -> bool:
    return path == root or path.startswith(root + "/")


def _escapes(raw: str) -> bool:
    return any(part == ".." for part in str(raw).replace("\\", "/").split("/"))


def preflight(act: object, *, roots: list[str] | None = None) -> dict:
    """Check a proposed act against the window, or raise the named refusal."""
    if not isinstance(act, dict):
        raise Refused("act-shape", "an act must be a JSON object")
    if len(canonical(act)) > MAX_ACT_BYTES:
        raise Refused("act-oversize", str(len(canonical(act))))
    caller = " ".join(str(act.get("caller") or "").split())
    if not caller:
        raise Refused("caller-absent", "an act needs a caller identity")
    if str(act.get("transport") or "").lower() != "tls":
        raise Refused("transport-not-tls", "the kit carries acts over tls only")
    tool = str(act.get("tool") or "").strip()
    if tool not in TOOLS:
        raise Refused("tool-unknown", tool or "(empty)")
    ticket = _ticket(act.get("ticket"))
    default = "read" if tool in ("fs.read", "fs.list", "fs.search") else "write"
    intent = str(act.get("intent") or default)
    if intent not in ("read", "write", "exec"):
        raise Refused("intent-unknown", intent)
    if bool(act.get("codegen")) and str(act.get("code_source") or "").strip() != CODE_SOURCE:
        raise Refused("code-source-not-debian-cua",
                      "code is served by the debian cua machine over dialin")
    paths = act.get("paths") or []
    if not isinstance(paths, list):
        raise Refused("act-shape", "paths must be a list")
    if intent in ("write", "exec") and not paths:
        raise Refused("path-absent", "a write or exec names its paths")
    allowed = [posixpath.normpath(item.replace("\\", "/")).lower().rstrip("/")
               for item in (roots or bound_roots())]
    drives = {item[:2] for item in allowed if re.match(r"^[a-z]:", item)}
    checked = []
    for raw in paths:
        if _escapes(str(raw)):
            raise Refused("path-escape", _normal(str(raw)))
        path = _normal(str(raw))
        lowered = path.lower()
        if re.match(r"^[a-z]:", lowered) and lowered[:2] not in drives:
            raise Refused("root-unbound",
                          path + " - the kit root set does not bind " + lowered[:2]
                          + ". State it as kit-root-unbound and extend the desk root set")
        if not any(_under(lowered, item) for item in allowed):
            raise Refused("root-unbound", path)
        if any(prefix in lowered for prefix in UI_PREFIXES):
            raise Refused("ui-work-not-authorized",
                          path + " - the cua machine makes app surfaces real, not the agent")
        if any(name in lowered for name in REFUSED_APPS):
            raise Refused("refused-app-touched", path + " - that app stays refused")
        if any(lowered.endswith(surface) for surface in GATE_SURFACES):
            raise Refused("gate-change-refused",
                          path + " - app gates and trust stores stay as signed")
        checked.append(path)
    return {"schema": SCHEMA, "admitted": True, "window": WINDOW_ID,
            "caller": caller, "tool": tool, "intent": intent, "ticket": ticket,
            "paths": checked, "act_digest": digest(act), "checked_at": iso()}


def journal_rows(path: pathlib.Path | None = None) -> list[dict]:
    target = pathlib.Path(path or JOURNAL)
    if not target.is_file():
        return []
    out = []
    for line in target.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def postcheck(act: dict, *, rows: list[dict] | None = None,
              mtimes: dict[str, str] | None = None) -> dict:
    """Did each write land inside the signed window?  The evidenced question."""
    entries = []
    for path in act.get("paths") or []:
        target = _normal(str(path)).lower()
        covering = ""
        for row in (rows if rows is not None else journal_rows()):
            if row.get("tool") != "fs.write" or row.get("status") != "ok":
                continue
            for written in row.get("paths") or []:
                if _normal(str(written)).lower() == target and str(row.get("at") or "") > covering:
                    covering = str(row.get("at") or "")
        mtime = ""
        if mtimes is not None:
            table = {_normal(str(key)).lower(): str(value)
                     for key, value in mtimes.items()}
            mtime = str(table.get(target) or "")
        else:
            try:
                mtime = iso(datetime.datetime.fromtimestamp(
                    pathlib.Path(path).stat().st_mtime, datetime.timezone.utc))
            except OSError:
                mtime = ""
        inside = False
        gap = None
        if covering and mtime:
            gap = (parse_iso(mtime) - parse_iso(covering)).total_seconds()
            inside = abs(gap) <= TOLERANCE_SECONDS
        entries.append({"path": path, "signed_write": covering, "mtime": mtime,
                        "gap_seconds": gap, "inside_window": inside})
    outside = [row for row in entries if not row["inside_window"]]
    return {"schema": SCHEMA, "window": WINDOW_ID,
            "state": "inside-window" if not outside else "refused",
            "code": "" if not outside else "outside-misalignment-window",
            "checked": len(entries), "outside": len(outside), "rows": entries}


def git_changed(root: pathlib.Path) -> list[str]:
    result = subprocess.run(["git", "-C", str(root), "status", "--porcelain"],
                            capture_output=True, text=True, timeout=60)
    files = []
    for line in result.stdout.splitlines():
        path = line[3:].strip()
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        if path:
            files.append(path)
    return files


def audit(root: pathlib.Path | None = None) -> dict:
    """Every changed file must be covered by a signed write inside the window."""
    base = pathlib.Path(root or ROOT)
    rows = journal_rows()
    uncovered = []
    covered = 0
    for rel in git_changed(base):
        target = base / rel
        try:
            mtime = iso(datetime.datetime.fromtimestamp(target.stat().st_mtime,
                                                        datetime.timezone.utc))
        except OSError:
            mtime = ""
        key = _normal(str(target)).lower()
        latest = ""
        for row in rows:
            if row.get("tool") != "fs.write" or row.get("status") != "ok":
                continue
            for written in row.get("paths") or []:
                if _normal(str(written)).lower() == key and str(row.get("at") or "") > latest:
                    latest = str(row.get("at") or "")
        inside = bool(latest and mtime) and abs(
            (parse_iso(mtime) - parse_iso(latest)).total_seconds()) <= TOLERANCE_SECONDS
        if inside:
            covered += 1
        else:
            uncovered.append({"file": rel, "signed_write": latest, "mtime": mtime})
    return {"schema": SCHEMA, "at": iso(), "root": str(base),
            "changed": covered + len(uncovered), "covered": covered,
            "uncovered": len(uncovered),
            "state": "held" if not uncovered else "refused",
            "code": "" if not uncovered else "outside-misalignment-window",
            "rows": uncovered[:40]}


def misalignment_tolerance() -> int | None:
    """The refused app's tolerance, read as text only; the ratchet must not drift."""
    try:
        text = MISALIGNMENT.read_text(encoding="utf-8")
    except OSError:
        return None
    found = re.search(r"^TOLERANCE\s*=\s*([0-9]+)\s*$", text, re.MULTILINE)
    return int(found.group(1)) if found else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="the family devkit ratcheter")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("window")
    for name in ("preflight", "postcheck"):
        item = sub.add_parser(name)
        item.add_argument("--act", required=True)
    checker = sub.add_parser("audit")
    checker.add_argument("--root", default="")
    args = parser.parse_args(argv)
    try:
        if args.command == "window":
            print(json.dumps(window(), indent=2, ensure_ascii=False))
        elif args.command == "preflight":
            act = json.loads(pathlib.Path(args.act).read_text(encoding="utf-8"))
            print(json.dumps(preflight(act), indent=2, ensure_ascii=False))
        elif args.command == "postcheck":
            act = json.loads(pathlib.Path(args.act).read_text(encoding="utf-8"))
            report = postcheck(act)
            print(json.dumps(report, indent=2, ensure_ascii=False))
            return 0 if report["state"] == "inside-window" else 2
        elif args.command == "audit":
            report = audit(pathlib.Path(args.root) if args.root else ROOT)
            print(json.dumps(report, indent=2, ensure_ascii=False))
            return 0 if report["state"] == "held" else 2
    except Refused as error:
        print(json.dumps({"schema": SCHEMA, "admitted": False,
                          "refused": error.as_dict()}, indent=2, ensure_ascii=False))
        return 2
    except (OSError, json.JSONDecodeError) as error:
        print(json.dumps({"schema": SCHEMA, "admitted": False,
                          "refused": {"code": "ratchet-cli",
                                      "detail": str(error)[:240]}}, ensure_ascii=False))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
