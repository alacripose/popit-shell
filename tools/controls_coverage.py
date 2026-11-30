"""What every shipped page offers as a control, and whether the pinned baseline paints it.

The ratchet in `tools/controls_audit.py` refuses a local padding, motion or press on a button of
an app's own. This reader is the other half: it lists the interactive elements the pages actually
carry and resolves each one to the pinned selector that reaches it — an element tier (`button`,
`select`, `summary`, an input's type), a role (`[role="button"]`), or an app class. An element no
pinned selector reaches is `control-baseline-uncovered`: the work list for the family surfaces,
starting with the call desk.

    python tools/controls_coverage.py            # text rows
    python tools/controls_coverage.py --json     # the same rows as JSON
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "ui"
sys.path.insert(0, str(ROOT))

import app_base  # noqa: E402

TAG_RE = re.compile(r"<(?P<tag>button|select|summary|textarea|input)\b(?P<attrs>[^>]*)>",
                    re.IGNORECASE)
CLASS_RE = re.compile(r'class="(?P<value>[^"]*)"')
TYPE_RE = re.compile(r'type="(?P<kind>[^"]+)"')
ROLE_RE = re.compile(r'role="(?P<role>[^"]+)"')
ELEMENT_RE = re.compile(r'(?P<tag>[a-z]+)(?:\[type="(?P<kind>[a-z-]+)"\])?')


def pins() -> tuple[set[tuple[str, str]], set[str], set[str]]:
    """The pinned selectors split into element (tag, type), role, and class names."""
    elements, roles, classes = set(), set(), set()
    for selector in app_base.CONTROL_SELECTORS + app_base.FIELD_SELECTORS:
        head = selector.strip().split(":")[0]
        role = re.fullmatch(r'\[role="(?P<role>[a-z]+)"\]', head)
        if role:
            roles.add(role.group("role"))
            continue
        if head.startswith("."):
            classes.add(head[1:])
            continue
        match = ELEMENT_RE.fullmatch(head)
        if match:
            elements.add((match.group("tag"), match.group("kind") or ""))
    return elements, roles, classes


def paint(attrs: str, tag: str) -> str:
    """Which pinned selector reaches this element, or an empty string."""
    elements, roles, classes = pins()
    found = CLASS_RE.search(attrs)
    for name in (found.group("value").split() if found else []):
        if name in classes:
            return "." + name
    role = ROLE_RE.search(attrs)
    if role and role.group("role") in roles:
        return f'[role="{role.group("role")}"]'
    kind = TYPE_RE.search(attrs)
    # An `<input>` may omit its type; HTML says that is a text field, so the pin's text field is
    # the selector that reaches it.
    kind_name = kind.group("kind") if kind else ("text" if tag == "input" else "")
    if kind_name and (tag, kind_name) in elements:
        return tag + (f'[type="{kind_name}"]' if kind_name else "")
    if (tag, "") in elements:
        return tag
    return ""


def read() -> dict:
    pages = {}
    for path in sorted(UI.glob("*.html")):
        text = path.read_text(encoding="utf-8")
        rows = []
        for match in TAG_RE.finditer(text):
            attrs = match.group("attrs")
            tag = match.group("tag").lower()
            if tag == "input" and 'type="hidden"' in attrs:
                continue
            rows.append({"tag": tag, "selector": paint(attrs, tag),
                         "line": text.count("\n", 0, match.start()) + 1})
        if rows:
            pages[path.name] = {"elements": rows,
                                "uncovered": sum(1 for row in rows if not row["selector"]),
                                "links_baseline": 'href="/controls.css"' in text}
    return {"schema": "popit.controls-coverage/1", "baseline": app_base.controls_digest(),
            "pinned": list(app_base.CONTROL_SELECTORS + app_base.FIELD_SELECTORS), "pages": pages}


def uncovered() -> list[dict]:
    rows = []
    for name, page in read()["pages"].items():
        for row in page["elements"]:
            if not row["selector"]:
                rows.append({"code": "control-baseline-uncovered", "page": name, **row})
        if not page["links_baseline"]:
            rows.append({"code": "button-baseline-unlinked", "page": name, "tag": "link",
                         "line": 1, "selector": "controls.css"})
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Read the pages for controls the baseline misses.")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = read()
    if args.json:
        print(json.dumps(report, indent=2))
        return 0
    rows = uncovered()
    for name, page in report["pages"].items():
        print(f"{name}: {len(page['elements'])} controls, {page['uncovered']} uncovered, "
              f"baseline {'linked' if page['links_baseline'] else 'not linked'}")
    for row in rows:
        if row["code"] == "control-baseline-uncovered":
            print(f"  {row['page']} line {row['line']}: <{row['tag']}> uncovered")
    return 1 if rows else 0


if __name__ == "__main__":
    sys.exit(main())
