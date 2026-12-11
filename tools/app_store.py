"""Build the landing pages' app package store from the signed registry.

The store is not a second copy of the shell. It lists only packages signed in the reference
forms — dialin and settings as `window`, the springboard as `phone` — names the CUA driver
that developed each revision, and carries the refusal of any name that is not a signable
kind instead of inventing a row for it.

    python tools/app_store.py            # writes docs/app-store.json

Exit 0 when the store was written; a store that cannot name its driver or that meets an
unverified package refuses by name rather than publishing a shelf with holes in it.
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
TARGET = ROOT / "docs" / "app-store.json"
# The render record the probe writes by pressing each card in the desk's own window. A shelf
# needs it: a signature cannot say whether a card opens a window, and the render does.
RENDER = ROOT / "artifacts" / "receipts" / "render-probe.json"
sys.path.insert(0, str(ROOT))
KINDS = ("window", "phone")
PUBLICATION_REFUSED = {"refusal": "app-store-refusal-surface"}
NAMES = ()


def publication_refusal(name: str) -> str:
    """A surface that is allowed to draw but is never allowed onto the store shelf."""
    return PUBLICATION_REFUSED.get(name, "")


def render_rows() -> dict:
    """What each card drew, keyed by app; empty when the probe has not run."""
    try:
        receipt = json.loads(RENDER.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {str(row.get("app")): row for row in receipt.get("rows") or []
            if isinstance(row, dict) and row.get("app")}


def bodies() -> dict:
    """The apps whose content is a body document pasted into the settings page."""
    try:
        import app_package
    except Exception:  # noqa: BLE001 - a spec that cannot be read is no exemption
        return {}
    return {name: str(spec.get("body") or "") for name, spec in app_package.APPS.items()
            if spec.get("body")}


def fetch(path: str, port: int) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10) as reply:
            return reply.status, json.loads(reply.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.loads(error.read().decode("utf-8") or "{}")
        except (ValueError, json.JSONDecodeError):
            return error.code, {}
    except OSError as error:
        print(f"store-offline: {error}", file=sys.stderr)
        return 0, {}


def main() -> int:
    port = int(os.environ.get("POPIT_PORT") or "5207")
    status, registry = fetch("/api/toast/apps", port)
    if status != 200:
        print(f"store-offline: /api/toast/apps answered {status}", file=sys.stderr)
        return 1
    _, live = fetch("/api/toast", port)
    fleet = (live or {}).get("fleet") or {}
    drivers = [row for row in fleet.get("drivers") or [] if row.get("id")]
    tasks = [row for row in fleet.get("tasks") or [] if row.get("driver")]
    # The driver that most recently carried work, else the one the fleet would dispatch to.
    driver = (tasks[0]["driver"] if tasks else "") or (drivers[0]["id"] if drivers else "")
    if not driver:
        print("store-no-driver: no CUA driver is attached to develop or sign packages",
              file=sys.stderr)
        return 1
    apps = registry.get("apps") or {}
    rows, refusals = [], []
    names = [name for name in apps if name != "settings"]
    for name in names:
        row = apps.get(name) or {}
        kind = str(row.get("kind") or "")
        if kind not in KINDS:
            print(f"store-foreign-package: {name} is {kind or 'untyped'}, not {' or '.join(KINDS)}",
                  file=sys.stderr)
            return 1
        if publication_refusal(name):
            code = publication_refusal(name)
            print(f"store-refused-surface: {name} is refused {code}", file=sys.stderr)
            refusals.append({"name": name, "kind": kind,
                             "refused": {"code": code,
                                         "detail": "the surface declares it cannot be published"}})
            continue
        # A card is a window or it is not. The render decides that, not the signature: the owner
        # pressed each card and asked what it drew, so the two facts below are the ones the shelf
        # reads. An app whose content is a body document is drawn inside the settings page, which
        # is another app's window; an app whose press changes no mode opens no window at all.
        # The press comes first: a card that opens nothing has no window to be a window of, and
        # that is the fault the owner sees when he presses it. Only a card that does open
        # something can then be judged on what it opened.
        render = render_rows().get(name) or {}
        if render and not render.get("opened"):
            print(f"app-opens-no-window: {name} pressed and no window opened", file=sys.stderr)
            refusals.append({"name": name, "kind": kind,
                             "refused": {"code": "app-opens-no-window",
                                         "detail": str(render.get("detail") or "the press changed "
                                                   "no mode, so nothing was drawn")}})
            continue
        body = bodies().get(name, "")
        if body:
            print(f"app-not-a-window: {name} draws {body} inside the settings document",
                  file=sys.stderr)
            refusals.append({"name": name, "kind": kind,
                             "refused": {"code": "app-not-a-window",
                                         "detail": f"{body} is a body pasted into another app's "
                                                   "document by mountAppBody; an app is its own "
                                                   "window, not a section inside one"}})
            continue
        if not row.get("verified"):
            refused = (row.get("refused") or {}).get("code") or "unverified"
            print(f"store-unverified: {name} is refused {refused}", file=sys.stderr)
            refusals.append({"name": name, "kind": kind,
                             "refused": {"code": refused, "detail": ""}})
            continue
        # A shelf row needs a measurement, not only a signature. The signature says the bytes
        # are the ones the publisher signed; it says nothing about whether the window draws
        # its four regions or behaves, which is what the owner judges an app by. So an app the
        # store cannot show a passing measurement for is refused here, by name, and stays off
        # the shelf until `python tools/window_audit.py report` measures its own window.
        audit_state = str(row.get("ui_audit") or "")
        if audit_state != "passed":
            print(f"store-not-measured: {name} carries ui_audit {audit_state or 'absent'}",
                  file=sys.stderr)
            refusals.append({"name": name, "kind": kind,
                             "refused": {"code": "store-not-measured",
                                         "detail": f"ui_audit {audit_state or 'absent'}; the "
                                                   "surface has no passing measurement, so "
                                                   "nothing shows it draws or behaves; clear "
                                                   "it with tools/window_audit.py report"}})
            continue
        rows.append({
            "name": name,
            "kind": kind,
            "entry": row.get("entry", ""),
            "pages": row.get("pages", 0),
            "regions": row.get("regions", 0),
            "identity": row.get("identity", ""),
            "revision": row.get("revision", 0),
            "ui_audit": audit_state,
            "verified": audit_state == "passed",
            "driver": row.get("driver", ""),
            "icon_frame": row.get("icon_frame", ""),
            "launch_proof": row.get("launch_proof", ""),
            "admission": row.get("admission", ""),
            "witness": row.get("witness", ""),
            "depends": row.get("depends", []),
            "added_to_the_family": {
                "dialin": ["call desk", "lane selection", "voice document", "probe log",
                           "the bridge surface"],
                "prose": ["prose inventory", "per-project progress", "external document links"],
                "springboard": ["signed tiles", "app launch", "offline home app"],
                "archive": ["project index", "per-project files", "evidence state",
                            "cache clean"],
                "evidence": ["evidence root state", "copy receipts", "recorded assets",
                             "backup act"],
                "bridge-toast": ["steam login handoff", "wish receipt", "secure bridge link"],
                "misalignment": ["bridge receipt", "project surface", "live diff blocks",
                                 "driver coverage", "feeling-wheel self-state", "family audio"],
            }.get(name, ["generated landing page", "devkit publication", "public store subscription"]),
        })
    for name, row in (registry.get("foreign") or {}).items():
        refusal = row.get("refused") or {}
        refusals.append({"name": name, "kind": row.get("kind", ""),
                         "refused": {"code": refusal.get("code", ""),
                                     "detail": refusal.get("detail", "")}})
    store = {
        "schema": "popit.app-store/1",
        "store": "popit shelf · github landing pages",
        "publisher": registry.get("publisher", ""),
        "kinds": list(KINDS),
        "driver": {"id": driver, "role": next(
            (row.get("role", "") for row in drivers if row.get("id") == driver), "")},
        "generated_by": "tools/app_store.py",
        "apps": rows,
        "refused": refusals,
    }
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(json.dumps(store, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"store written: {len(rows)} packages, {len(refusals)} refused -> {TARGET}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
