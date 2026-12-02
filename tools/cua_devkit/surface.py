"""A surface the kit hands to a person is admitted like a package: TLS, and the family dual signature.

The defect this module exists for is real and was committed here: `probes/freebuff_debian_surface.py`
reported a running app's sign-in link as `held`, and that link was `http://127.0.0.1:40959/...` — a
plaintext loopback carrying a login token, with no signer at all. The kit had gates for acts (an Axis
ticket), for workspaces (no `/mnt/`), and for packages (two distinct trusted Ed25519 keys), but none
for the surface it asked a person to open. So the kit authored a lowered security surface and called
it evidence.

The family convention is written in `probes/2026-11-29-family-project-stage-receipts.md`: the signing
class is the family *dual* signature, two distinct trusted keys, with `dual-signing-absent:…` refusals.
This module applies that same convention to surfaces:

* the scheme must be `https`; a plaintext loopback is `plaintext-loopback-surface`, any other
  plaintext host is `plaintext-surface`;
* the surface must carry two signer records; fewer is `surface-not-dual-signed`;
* the two records must be two distinct keys; one key twice is `surface-one-key-signed-twice`;
* both keys must be in the family trust set; anything else is `surface-signer-untrusted`;
* a signer whose signature did not verify is `surface-signature-invalid`.

Only a payload that passes all six is `held`. A refusal is the kit's answer, not a warning: the
`Dispatch` replaces the result with the refusal, records it in the ledger, and the caller cannot read
the surface as admitted.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

from blake3 import blake3

SCHEMA = "popit.cua-devkit-surface/1"
LOOPBACK = {"127.0.0.1", "::1", "localhost", "0.0.0.0"}
# The two keys the family already trusts: the Popit settings publisher and the Owner desk.
TRUSTED = {
    "blake3:bd1365d29c356b1ecd218b536f3e8eabee689a73": "Popit settings publisher",
    "blake3:fd55a62beef92470ac4b8d40b7afcd8a0414b8e9": "Owner desk",
}
REQUIRED_SIGNERS = 2
LINK_KEYS = re.compile(r"(?i)(^|_)(link|url|uri|origin|href|surface)($|_)")


class SurfaceRefusal(ValueError):
    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def _signers(rows) -> list[dict]:
    out = []
    for row in rows or []:
        if isinstance(row, str):
            out.append({"name": "", "key": row, "verified": False})
        elif isinstance(row, dict):
            out.append({"name": str(row.get("name", "")), "key": str(row.get("key", "")),
                        "verified": bool(row.get("verified", row.get("ok", False)))})
    return out


def admit(url: str, signers=None) -> dict:
    """Admit a surface, or refuse it by name. Never returns `held` for a plaintext loopback."""
    parts = urlsplit(url or "")
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    rows = _signers(signers)
    keys = [row["key"] for row in rows]
    payload = {"schema": SCHEMA, "scheme": scheme, "host": host,
               "host_is_loopback": host in LOOPBACK,
               "url_digest": "blake3:" + blake3((url or "").encode("utf-8")).hexdigest(),
               "signers": [{"name": row["name"], "key": row["key"]} for row in rows],
               "refusal": "", "refusals": []}
    if scheme != "https":
        code = "plaintext-loopback-surface" if host in LOOPBACK else "plaintext-surface"
        payload["refusals"].append({"code": code, "detail": f"{scheme or 'no'} scheme on {host or 'no host'}"})
    if len(rows) < REQUIRED_SIGNERS:
        payload["refusals"].append({"code": "surface-not-dual-signed",
                                    "detail": f"{len(rows)} signer record(s); the family requires "
                                              f"{REQUIRED_SIGNERS} distinct keys"})
    if len(set(keys)) < len(keys):
        payload["refusals"].append({"code": "surface-one-key-signed-twice",
                                    "detail": "the same key appears more than once"})
    for row in rows:
        if row["key"] not in TRUSTED:
            payload["refusals"].append({"code": "surface-signer-untrusted", "detail": row["key"][:90]})
        elif not row["verified"]:
            payload["refusals"].append({"code": "surface-signature-invalid", "detail": row["key"][:90]})
    if len({row["key"] for row in rows if row["key"] in TRUSTED}) < REQUIRED_SIGNERS:
        if not any(row["code"] == "surface-not-dual-signed" for row in payload["refusals"]):
            payload["refusals"].append({"code": "surface-not-dual-signed",
                                        "detail": "fewer than two trusted distinct keys"})
    payload["state"] = "held" if not payload["refusals"] else "refused"
    payload["refusal"] = payload["refusals"][0]["code"] if payload["refusals"] else ""
    body = {key: value for key, value in payload.items() if key != "digest"}
    payload["digest"] = "blake3:" + blake3(json.dumps(body, sort_keys=True, separators=(",", ":"),
                                                     ensure_ascii=False).encode("utf-8")).hexdigest()
    return payload


def scan(value, path: str = "") -> list[tuple[str, str]]:
    """Every `(path, url)` a result carries under a link-shaped key."""
    found: list[tuple[str, str]] = []
    if isinstance(value, dict):
        for key, item in value.items():
            child = f"{path}.{key}" if path else str(key)
            if isinstance(item, str) and LINK_KEYS.search(str(key)) and "://" in item:
                found.append((child, item))
            else:
                found.extend(scan(item, child))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found.extend(scan(item, f"{path}[{index}]"))
    return found


def guard(payload: dict, signers=None) -> dict | None:
    """Return a refusal payload when `payload` carries a surface that is not admitted."""
    for path, url in scan(payload):
        verdict = admit(url, signers if signers is not None else payload.get("signers"))
        if verdict["state"] != "held":
            return {"schema": SCHEMA, "state": "refused", "refusal": verdict["refusal"],
                    "refusals": verdict["refusals"], "field": path,
                    "url_digest": verdict["url_digest"], "host": verdict["host"],
                    "scheme": verdict["scheme"], "signers": verdict["signers"],
                    "detail": "the kit does not hand a person a lowered security surface: a link "
                              "needs https and the family dual signature (two distinct trusted keys)",
                    "digest": verdict["digest"]}
    return None
