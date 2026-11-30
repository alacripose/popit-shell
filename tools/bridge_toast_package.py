#!/usr/bin/env python3

from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app_package  # noqa: E402
import envelope  # noqa: E402
from settings_package import SettingsPackage  # noqa: E402

NAME = "bridge-toast"
DESK_SIGNER = "Owner desk"


def main() -> int:
    settings = SettingsPackage(ROOT / "runlogs/toast/settings",
                               trust_path=ROOT / "runlogs/toast/envelope-trust.json")
    apps = app_package.AppPackages(ROOT / "runlogs/toast", ROOT / "ui", settings=settings)
    desk_key = ROOT / "runlogs/toast/desk.key"
    desk_pem = (ROOT / "runlogs/toast/desk.pem").read_text(encoding="utf-8").strip()

    document = apps.publish(NAME, second=(DESK_SIGNER, desk_key, desk_pem))
    verified = apps.verify(NAME)
    held = json.loads((ROOT / "runlogs/toast/apps.json").read_text(encoding="utf-8"))
    package = pathlib.Path(held["apps"][NAME]["package"])
    record = json.loads((package / "signature.json").read_text(encoding="utf-8"))
    signatures = record.get("signatures") or []
    if len(signatures) != 2:
        raise SystemExit(f"REFUSED app-dual-required: {len(signatures)} signatures")
    unsigned = {key: value for key, value in record.items()
                if key not in ("signature", "signatures")}
    keys = []
    for item in signatures:
        public_key = str(item.get("public_key") or "")
        if not envelope.verify_payload(unsigned, str(item.get("signature") or ""), public_key):
            raise SystemExit(f"REFUSED app-dual-signature: {item.get('signer')}")
        if not envelope.trusted(public_key, trust_path=settings.trust_path):
            raise SystemExit(f"REFUSED app-dual-untrusted: {item.get('signer')}")
        keys.append(public_key)
    if len(set(keys)) != 2:
        raise SystemExit("REFUSED app-dual-distinct: one key signed twice")
    tampered = dict(unsigned, app="tampered")
    if envelope.verify_payload(tampered, str(signatures[0].get("signature") or ""),
                               str(signatures[0].get("public_key") or "")):
        raise SystemExit("REFUSED app-dual-signature: tamper accepted")

    print(json.dumps({
        "ok": True,
        "app": NAME,
        "identity": verified["identity"],
        "package": str(package.relative_to(ROOT)),
        "dual_signed": verified.get("dual_signed"),
        "signers": verified.get("signers"),
        "fingerprints": ["blake3:" + envelope.fingerprint(key) for key in keys],
        "tamper": "refused",
        "result": document,
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
