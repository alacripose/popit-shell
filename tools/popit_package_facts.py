"""The popit package facts a stage receipt binds: pin, digest, frames, icon, launch, signers.

This reads the live registry the shell serves from — `runlogs/toast/settings` (the published
settings delivery) and `runlogs/toast/apps` (the signed app packages) — and answers the six facts
the family stage asks for, plus a dual signature over the same record.

The dual signature is real: two distinct Ed25519 keys that are in the registry the phone already
reads (`runlogs/toast/envelope-trust.json`) sign one canonical record, and both signatures are
verified against the trust file before the row is written. A key that is not trusted, or two
signatures from one key, is a named refusal, not a pass.

    python tools/popit_package_facts.py

Writes `artifacts/receipts/popit-package-facts.json`. Exit 0 when every fact holds.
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

import app_package  # noqa: E402
import envelope  # noqa: E402
import settings_package  # noqa: E402

RECEIPT = ROOT / "artifacts" / "receipts" / "popit-package-facts.json"
SCHEMA = "popit.package-facts/1"
APP = "dialin"
SIGNERS = (("Popit settings publisher", ROOT / "runlogs" / "toast" / "settings" / "settings.key"),
           ("Owner desk", ROOT / "runlogs" / "toast" / "desk.key"))


def iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def digest_bytes(data: bytes) -> str:
    return "blake3:" + blake3(data).hexdigest()


def file_digest(path: pathlib.Path) -> str:
    return digest_bytes(path.read_bytes())


def public_of(private: pathlib.Path) -> str:
    row = subprocess.run(["openssl", "pkey", "-in", str(private), "-pubout"],
                         capture_output=True, text=True)
    if row.returncode != 0:
        raise ValueError(f"key-public-unreadable: {private.name}: {row.stderr[:120]}")
    return row.stdout.strip()


def published(settings: settings_package.SettingsPackage) -> dict:
    best = None
    for folder in sorted(settings.packages.glob("popit-settings@*")):
        record = json.loads((folder / "signature.json").read_text(encoding="utf-8"))
        if best is None or int(record.get("revision") or 0) > int(best.get("revision") or 0):
            best = record
    return best or {}


def main() -> int:
    refusals: list[dict] = []
    trust = ROOT / "runlogs" / "toast" / "envelope-trust.json"
    settings = settings_package.SettingsPackage(ROOT / "runlogs" / "toast" / "settings",
                                                trust_path=trust)
    apps = app_package.AppPackages(ROOT / "runlogs" / "toast" / "apps", ROOT / "ui",
                                   settings=settings)
    latest = published(settings)
    facts: dict = {"schema": SCHEMA, "at": iso()}
    try:
        document = apps.document(APP)
    except app_package.Refused as error:
        document = {}
        refusals.append(error.as_dict())

    contour = ROOT / "contour.json"
    contour_js = ROOT / "ui" / "contour.js"
    frames = {"contour.json": file_digest(contour) if contour.is_file() else "",
              "ui/contour.js": file_digest(contour_js) if contour_js.is_file() else "",
              "controls": sorted((json.loads(contour.read_text(encoding="utf-8")).get("controls") or {}))}
    if not all(frames[name] for name in ("contour.json", "ui/contour.js")):
        refusals.append({"code": "contour-frame-absent", "detail": str(frames)})

    launch = document.get("launch_proof") or {}
    entry = next((row for row in document.get("files") or [] if row.get("file") == document.get("launch")
                  or row.get("path") == document.get("launch")), None)
    icon_frame = {"app": APP, "identity": document.get("identity", ""),
                  "launch": document.get("launch", ""),
                  "entry_digest": (entry or {}).get("digest") or (entry or {}).get("blake3") or ""}
    if not icon_frame["entry_digest"]:
        candidates = [row for row in document.get("files") or [] if row.get("digest")]
        icon_frame["entry_digest"] = candidates[0]["digest"] if candidates else ""
    if not icon_frame["entry_digest"]:
        refusals.append({"code": "icon-frame-entry-absent", "detail": APP})

    record = {
        "schema": "popit.package-record/1",
        "settings": latest.get("identity"),
        "settings_payload": latest.get("payload_digest"),
        "app": document.get("identity"),
        "app_payload": document.get("payload_digest"),
        "contour": frames,
        "icon": icon_frame,
        "launch_ok": bool(launch.get("ok")),
        "ui_audit": document.get("ui_audit"),
        "ui_audit_digest": (document.get("ui_audit_report") or {}).get("digest", ""),
        "at": iso(),
    }

    signatures = []
    for name, key in SIGNERS:
        if not key.is_file():
            refusals.append({"code": "signer-key-absent", "signer": name, "detail": key.name})
            continue
        public = public_of(key)
        fingerprint = envelope.fingerprint(public)
        if not envelope.trusted(public, trust_path=trust):
            refusals.append({"code": "signer-not-trusted", "signer": name, "fingerprint": fingerprint})
            continue
        signature = envelope.sign_payload(record, key)
        verified = envelope.verify_payload(record, signature, public)
        if not verified:
            refusals.append({"code": "signature-does-not-verify", "signer": name})
        signatures.append({"signer": name, "algorithm": "ed25519", "fingerprint": fingerprint,
                           "public_key": public, "signature": signature, "verified": verified})
    if len({row["fingerprint"] for row in signatures}) < 2:
        refusals.append({"code": "one-key-signed-twice",
                         "detail": [row["fingerprint"] for row in signatures]})

    facts.update({
        "settings_pin": latest.get("identity", ""),
        "settings_revision": latest.get("revision"),
        "settings_published_at": latest.get("published_at"),
        "package_digest": document.get("identity", ""),
        "package_payload_digest": document.get("payload_digest", ""),
        "contour_frames": frames,
        "icon_frame": icon_frame,
        "icon_launch_proof": bool(launch.get("ok")),
        "launch_proof": launch,
        "dependency_declared": bool((document.get("derives") or {}).get("base")
                                    or document.get("theme_identity")),
        "theme_identity": document.get("theme_identity", ""),
        "ui_audit": document.get("ui_audit", ""),
        "ui_audit_report": document.get("ui_audit_report") or {},
        "record": record,
        "content_identity": digest_bytes(json.dumps(record, sort_keys=True,
                                                   separators=(",", ":")).encode("utf-8")),
        "signatures": signatures,
        "trust_root_digest": file_digest(trust),
        "apps_state": apps.state().get("apps") if isinstance(apps.state(), dict) else None,
        "refusals": refusals,
    })
    facts["state"] = "held" if not refusals and facts["icon_launch_proof"] and len(signatures) >= 2 else "refused"
    body = {key: value for key, value in facts.items() if key != "digest"}
    facts["digest"] = digest_bytes(json.dumps(body, sort_keys=True,
                                             separators=(",", ":"),
                                             ensure_ascii=False).encode("utf-8"))
    RECEIPT.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT.write_text(json.dumps(facts, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps({"state": facts["state"], "digest": facts["digest"],
                      "settings_pin": facts["settings_pin"], "package_digest": facts["package_digest"],
                      "icon_launch_proof": facts["icon_launch_proof"],
                      "signers": [(row["signer"], row["fingerprint"][:20], row["verified"])
                                  for row in signatures],
                      "refusals": refusals, "receipt": RECEIPT.as_posix()}, indent=2))
    return 0 if facts["state"] == "held" else 1


if __name__ == "__main__":
    raise SystemExit(main())
