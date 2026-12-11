"""The render probe: what each desk card draws when it is pressed, read from the live window.

Owner's standard: an app either draws a real window and behaves, draws no window at all, or draws
something that is not a real window. A diff cannot tell those apart, so this drives the desk's own
window: it sends the same message the SpringBoard sends when a tile is pressed, then reads the
document the window is showing.

    POPIT_PORT=5307 python tools/render_probe.py

It writes `artifacts/receipts/render-probe.json`. It reads and navigates; it never posts a
measurement, never signs and never republishes. The desk must be started with `--measure`, because
the press is an act probe and an act against the owner's desk is refused by name.

Each row carries:
* `mode`, `name`, `identity`, `surface` — what the window says it is showing;
* `panel` — whether the settings panel is still drawn under it (an app inside another app);
* `toast` — the window's own height, a page pasted into the desk pushes it taller;
* `opened` — false when the press changed no mode, which is a card that opens no window.
"""
from __future__ import annotations

import json
import os
import pathlib
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
SHELL = f"http://127.0.0.1:{os.environ.get('POPIT_PORT') or '5207'}"
RECEIPT = ROOT / "artifacts" / "receipts" / "render-probe.json"
# The cards the desk shows, in the order it shows them, and the desk itself to return to.
CARDS = ("dialin", "settings", "store", "refusal", "prose", "archive", "evidence",
         "misalignment", "bridge-toast", "springboard")
SCHEMA = "popit.render-probe/1"


def call(path: str, body: dict | None = None, timeout: float = 15.0) -> dict:
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(SHELL + path, data=data, method="POST" if body else "GET",
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            return json.loads(reply.read() or b"{}")
    except urllib.error.HTTPError as error:
        try:
            return json.loads(error.read() or b"{}")
        except (ValueError, OSError):
            return {}
    except OSError:
        return {}


def state() -> dict:
    """The window's own readout: what it is drawing right now."""
    key = str(call("/api/toast/window/eval", {"name": "windowState"}).get("id") or "")
    for _ in range(20):
        time.sleep(0.6)
        reply = call(f"/api/toast/window/eval?id={key}")
        value = (reply or {}).get("value")
        if isinstance(value, str) and value:
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return {}
    return {}


def press(app: str) -> dict:
    key = str(call("/api/toast/window/eval", {"name": "openApp", "arg": app}).get("id") or "")
    for _ in range(20):
        time.sleep(0.6)
        reply = call(f"/api/toast/window/eval?id={key}")
        value = (reply or {}).get("value")
        if isinstance(value, str) and value:
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return {}
    return {}


def row(app: str, before: dict, after: dict) -> dict:
    mode = str(after.get("mode") or "")
    surface = str(after.get("surface") or "")
    opened = mode != str(before.get("mode") or "") or surface != str(before.get("surface") or "")
    if app == "dialin":
        # The desk is the window with no mode: pressing it from the desk changes nothing, which
        # is the window it draws, not a card that opens none.
        opened = surface == "desk" and not mode
    if app == "springboard":
        opened = bool(after.get("board"))
    return {"app": app, "opened": opened,
            "mode": mode, "name": str(after.get("name") or ""),
            "identity": str(after.get("identity") or ""),
            "surface": surface, "panel": bool(after.get("panel")),
            "toast": int(after.get("toast") or 0),
            "detail": (f'mode "{mode}" · name "{after.get("name") or ""}" · '
                       f'panel {"true" if after.get("panel") else "false"} · '
                       f'toast {int(after.get("toast") or 0)}')}


def main() -> int:
    before = state()
    if not before:
        print("render-probe-window-absent: start the desk with --measure", flush=True)
        return 1
    rows = []
    for app in CARDS:
        press("dialin")          # back to the desk before each press, so nothing is inherited
        time.sleep(3)
        was = state()
        press(app)
        time.sleep(4)
        rows.append(row(app, was, state()))
    receipt = {"schema": SCHEMA, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "shell": SHELL, "rows": rows,
               "no-window": [r["app"] for r in rows if not r["opened"]]}
    RECEIPT.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for r in rows:
        print(f'{r["app"]:12s} opened={str(r["opened"]):5s} {r["detail"]}')
    print(f"written {RECEIPT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
