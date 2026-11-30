"""The family's project setup baseline, read from its one authority.

`app_base.PROJECT_SETUP` is the record every app package is built against: a ticket before the
change, a refusal named by code, a failure the program writes itself, a ledger beside an authority
row, the CI that runs the gates, the landing page rendered from pins, the driver that carried a
republish, and drawn copy read by the family checker. This module does not copy that record — a
copy is how the two baselines drift. It reads the canonical dict and pins the digest the kit was
built against, so a baseline that changed under the kit is `project-setup-stale` rather than a
silent difference.

Import is lazy: a caller that never asks for the baseline does not pay for `app_base`'s imports.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = "popit.project-setup/1"
PINNED_DIGEST = "blake3:7bae0196b20502b4124d29b909934647ce15d44b67f00f92af08bd35cc65058d"


def _authority():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    import app_base

    return app_base


def baseline() -> dict:
    return dict(_authority().PROJECT_SETUP)


def digest() -> str:
    return _authority().project_digest()


def refusal() -> str | None:
    """The baseline as the kit holds it, or the code that says it moved."""
    try:
        record = baseline()
        live_digest = digest()
    except Exception as error:
        return "project-setup-unreadable:" + type(error).__name__
    if record.get("schema") != SCHEMA:
        return "project-setup-schema"
    empty = sorted(name for name, value in record.items()
                   if name != "schema" and not str(value or "").strip())
    if empty:
        return "project-setup-field-empty:" + ",".join(empty)
    if live_digest != PINNED_DIGEST:
        return "project-setup-stale"
    return None
