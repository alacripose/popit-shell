# Owner witness for dial-in civilians.
#
# A witness is not a list row and not a DTMF tone. The owner hears the exact
# civilian voice line, then confirms the audition receipt. The ledger binds the
# civilian, package identity, voice profile, line and audio/receipt digests and
# carries two distinct Ed25519 signatures over the same record.
from __future__ import annotations
import base64
import json
import pathlib
import re
import secrets
import shutil
import threading
import time
from blake3 import blake3
import dialin
import envelope
import voice_config

SCHEMA = "popit.dialin-witness/1"
LEDGER_SCHEMA = "popit.dialin-witness-ledger/1"
PENDING_SECONDS = 600
SIGNER = "dialin-witness"
PUBLISHER = "popit-publisher"


def _b3(data: bytes) -> str:
    return "blake3:" + blake3(data).hexdigest()


def _voice_code_digest() -> str:
    root = pathlib.Path(__file__).resolve().parent
    hasher = blake3()
    for name in ("voice.py", "voice_model.py", "voice_frames.py",
                 "spectrogram_voice.py", "voice_config.py"):
        hasher.update(name.encode("utf-8"))
        hasher.update((root / name).read_bytes())
    return "blake3:" + hasher.hexdigest()


VOICE_CODE_DIGEST = _voice_code_digest()


def _canon(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


class Refused(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail

    def as_dict(self) -> dict:
        return {"code": self.code, "detail": self.detail}


class WitnessLedger:
    def __init__(self, root: pathlib.Path, *, publisher_key: pathlib.Path, publisher_public: str,
                 trust_path: pathlib.Path, owner: str = "Alacrity") -> None:
        self.root = pathlib.Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.key_path = self.root / "witness.key"
        self.public_path = self.root / "witness.pem"
        self.ledger_path = self.root / "witnesses.json"
        self.trust_path = pathlib.Path(trust_path)
        self.owner = owner
        if not self.key_path.exists() or not self.public_path.exists():
            envelope.keygen(self.key_path, self.public_path)
        self.public_key = self.public_path.read_text(encoding="utf-8").strip()
        self.publisher_key = pathlib.Path(publisher_key)
        self.publisher_public = str(publisher_public).strip()
        envelope.trust_key(self.public_key, SIGNER, self.trust_path)
        envelope.trust_key(self.publisher_public, PUBLISHER, self.trust_path)
        self.baseline_digest = _b3(voice_config.BASELINE_PATH.read_bytes())
        self.entries: list[dict] = []
        self.pending: dict[str, dict] = {}
        self.verified: dict[str, bool] = {}
        self.issues: list[dict] = []
        self.lock = threading.RLock()
        self._load()

    def _load(self) -> None:
        if not self.ledger_path.exists():
            return
        try:
            body = json.loads(self.ledger_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            self.issues.append({"code": "ledger-unreadable", "detail": str(error)[:240]})
            return
        rows = body.get("entries") if isinstance(body, dict) else None
        if not isinstance(rows, list):
            self.issues.append({"code": "ledger-shape", "detail": "entries must be a list"})
            return
        for entry in rows:
            try:
                self.verify(entry)
            except Refused as error:
                self.issues.append(error.as_dict())
            else:
                self.entries.append(entry)

    def _save(self) -> None:
        body = {"schema": LEDGER_SCHEMA, "entries": self.entries}
        target = self.ledger_path.with_name(self.ledger_path.name + ".new")
        target.write_text(json.dumps(body, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        target.replace(self.ledger_path)

    def sign(self, record: dict) -> dict:
        unsigned = {key: value for key, value in record.items() if key not in ("signatures", "witness_digest")}
        digest = _b3(_canon(unsigned))
        signed = {**unsigned, "witness_digest": digest}
        signed["signatures"] = [
            {"signer": SIGNER, "public_key": self.public_key, "algorithm": envelope.SIGNATURE_ALGORITHM,
             "signature": envelope.sign_payload(unsigned, self.key_path)},
            {"signer": PUBLISHER, "public_key": self.publisher_public, "algorithm": envelope.SIGNATURE_ALGORITHM,
             "signature": envelope.sign_payload(unsigned, self.publisher_key)},
        ]
        return signed

    def verify(self, record: dict) -> dict:
        if not isinstance(record, dict) or record.get("schema") != SCHEMA:
            raise Refused("witness-schema", "not a witness record")
        unsigned = {key: value for key, value in record.items() if key not in ("signatures", "witness_digest")}
        digest = _b3(_canon(unsigned))
        if record.get("witness_digest") != digest:
            raise Refused("witness-digest", "the witness digest does not recompute")
        cache_key = _b3(_canon(record))
        with self.lock:
            if self.verified.get(cache_key):
                return {"ok": True, "witness_digest": digest,
                        "signers": [item.get("signer") for item in record.get("signatures") or []]}
        signatures = record.get("signatures")
        if not isinstance(signatures, list) or len(signatures) < 2:
            raise Refused("signature-absent", "two signatures are required")
        seen: set[str] = set()
        for item in signatures:
            public_key = str(item.get("public_key") or "")
            if not public_key or public_key in seen:
                raise Refused("signature-not-dual", "the same key signed twice")
            seen.add(public_key)
            if not envelope.verify_payload(unsigned, str(item.get("signature") or ""), public_key):
                raise Refused("witness-signature", str(item.get("signer") or "signer"))
            if not envelope.trusted(public_key, trust_path=self.trust_path):
                raise Refused("witness-untrusted", envelope.fingerprint(public_key))
        with self.lock:
            self.verified[cache_key] = True
        return {"ok": True, "witness_digest": digest, "signers": [item.get("signer") for item in signatures]}

    def _ready(self, row: dict) -> None:
        if row.get("kind") == "human":
            raise Refused("witness-human", "the owner is not a civilian to witness")
        if not row.get("verified") or not row.get("package_identity") or not row.get("package_digest"):
            raise Refused("witness-package-unverified", str(row.get("id") or ""))

    def _binding(self, row: dict, made: dict, text: str) -> dict:
        profile = dict(made)
        return {
            "civilian": {"id": row["id"], "name": row["name"], "number": row["number"],
                         "role": row.get("role", ""), "kind": row.get("kind", ""),
                         "package_identity": row.get("package_identity", ""),
                         "package_digest": row.get("package_digest", "")},
            "line": text,
            "text_digest": _b3(text.encode("utf-8")),
            "voice": {"profile": profile.get("profile", ""), "label": profile.get("label", ""),
                      "engine": profile.get("engine", ""), "corpus_voice": profile.get("corpus_voice", ""),
                      "corpus_voice_b": profile.get("corpus_voice_b", ""), "blend": profile.get("blend", 0),
                      "voice_type": profile.get("voice_type", ""), "f0_hz": profile.get("f0_hz", 0),
                      "formant_scale": profile.get("formant_scale", 0),
                      "baseline_digest": profile.get("baseline_digest", ""),
                      "voice_code_digest": VOICE_CODE_DIGEST},
            "audio": {"digest": profile.get("digest", ""), "content_digest": profile.get("content_digest", ""),
                      "audio_digest": profile.get("audio_digest", ""), "receipt_digest": profile.get("receipt_digest", ""),
                      "audio_path": profile.get("audio_path", ""), "receipt_path": profile.get("receipt_path", ""),
                      "bytes": profile.get("bytes", 0), "seconds": profile.get("seconds", 0)},
        }

    @staticmethod
    def _receipt_core(receipt: dict) -> dict:
        return {key: value for key, value in receipt.items()
                if key not in ("receipt_digest", "digest", "audio_path", "receipt_path")}

    def _check_artifact(self, audio: dict, voice: dict, line: str) -> dict:
        retained_audio = pathlib.Path(str(audio.get("retained_audio") or ""))
        retained_receipt = pathlib.Path(str(audio.get("retained_receipt") or ""))
        if not retained_audio.is_file() or not retained_receipt.is_file():
            raise Refused("witness-artifact-absent", str(retained_audio))
        if _b3(retained_audio.read_bytes()) != audio.get("audio_digest"):
            raise Refused("witness-audio-changed", str(retained_audio))
        try:
            receipt = json.loads(retained_receipt.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise Refused("witness-receipt-unreadable", str(error)[:240]) from error
        if receipt.get("receipt_digest") != _b3(_canon(self._receipt_core(receipt))):
            raise Refused("witness-receipt-digest", str(retained_receipt))
        if receipt.get("audio_digest") != audio.get("audio_digest") or receipt.get("content_digest") != audio.get("content_digest"):
            raise Refused("witness-receipt-changed", str(retained_receipt))
        if receipt.get("text") != line or receipt.get("text_digest") != _b3(line.encode("utf-8")):
            raise Refused("witness-receipt-line", str(retained_receipt))
        if receipt.get("voice_type") != voice.get("voice_type"):
            raise Refused("witness-receipt-voice", str(retained_receipt))
        baseline = receipt.get("baseline") or {}
        if baseline.get("corpus_voice") != voice.get("corpus_voice") or baseline.get("corpus_voice_b") != voice.get("corpus_voice_b"):
            raise Refused("witness-receipt-corpus", str(retained_receipt))
        if round(float(baseline.get("blend") or 0), 6) != round(float(voice.get("blend") or 0), 6):
            raise Refused("witness-receipt-blend", str(retained_receipt))
        if round(float(baseline.get("f0_hz") or 0), 3) != round(float(voice.get("f0_hz") or 0), 3):
            raise Refused("witness-receipt-f0", str(retained_receipt))
        if round(float(baseline.get("formant_scale") or 0), 6) != round(float(voice.get("formant_scale") or 0), 6):
            raise Refused("witness-receipt-formant", str(retained_receipt))
        if round(float(receipt.get("seconds") or 0), 4) != round(float(audio.get("seconds") or 0), 4):
            raise Refused("witness-receipt-seconds", str(retained_receipt))
        return receipt

    def _retain(self, binding: dict) -> dict:
        audio = pathlib.Path(str(binding["audio"].get("audio_path") or ""))
        receipt = pathlib.Path(str(binding["audio"].get("receipt_path") or ""))
        if not audio.is_file() or not receipt.is_file():
            raise Refused("witness-artifact-absent", str(audio))
        digest = str(binding["audio"].get("audio_digest") or "")
        if not digest.startswith("blake3:"):
            raise Refused("witness-audio-digest", str(audio))
        folder = self.root / "artifacts" / re.sub(r"[^a-z0-9-]+", "-", str(binding["civilian"]["id"]).lower()).strip("-")
        folder.mkdir(parents=True, exist_ok=True)
        suffix = digest.split(":", 1)[1]
        retained_audio = folder / (suffix + ".wav")
        retained_receipt = folder / (suffix + ".receipt.json")
        shutil.copyfile(audio, retained_audio)
        if _b3(retained_audio.read_bytes()) != digest:
            raise Refused("witness-audio-changed", str(audio))
        shutil.copyfile(receipt, retained_receipt)
        binding["audio"]["retained_audio"] = str(retained_audio)
        binding["audio"]["retained_receipt"] = str(retained_receipt)
        self._check_artifact(binding["audio"], binding["voice"], binding["line"])
        return binding

    def _verify_package(self, row: dict, roster) -> None:
        if roster is None:
            raise Refused("witness-package-unverified", "a package verifier is required")
        target = pathlib.Path(str(row.get("package") or ""))
        try:
            checked = roster.verify_package(target)
        except Exception as error:
            raise Refused("witness-package-unverified", str(error)[:240]) from error
        if checked.get("digest") != row.get("package_digest") or checked.get("identity") != row.get("package_identity"):
            raise Refused("witness-package-changed", str(row.get("id") or ""))

    def audition(self, row: dict, voice, text: str, roster) -> dict:
        self._ready(row)
        self._verify_package(row, roster)
        line = " ".join(str(text or "").split())[:1200]
        if not line:
            raise Refused("witness-line-empty", str(row.get("id") or ""))
        made = voice.render(str(row["id"]), line)
        binding = self._binding(row, made, line)
        token = secrets.token_urlsafe(24)
        with self.lock:
            now = time.time()
            self.pending = {key: item for key, item in self.pending.items()
                            if now - float(item.get("at") or 0) <= PENDING_SECONDS}
            self.pending[token] = {"binding": binding, "line": line, "at": now}
        return {"ok": True, "state": "auditioned", "witness_token": token,
                "civilian": binding["civilian"], "line": line, "profile": made["profile"],
                "profile_label": made.get("label", ""), "corpus_voice": made.get("corpus_voice", ""),
                "corpus_voice_b": made.get("corpus_voice_b", ""), "blend": made.get("blend", 0),
                "f0_hz": made.get("f0_hz", 0), "formant_scale": made.get("formant_scale", 0),
                "engine": "spectrogram",
                "audio_mime": "audio/wav", "audio_b64": base64.b64encode(made["audio"]).decode("ascii"),
                "bytes": made["bytes"], "seconds": made["seconds"], "digest": made["digest"],
                "content_digest": made.get("content_digest", ""), "audio_digest": made.get("audio_digest", ""),
                "receipt_digest": made.get("receipt_digest", ""), "text_digest": binding["text_digest"],
                "package_identity": row.get("package_identity", "")}

    def confirm(self, row: dict, voice, token: str, roster, *, played: bool = False,
                played_seconds: float = 0.0) -> dict:
        self._ready(row)
        self._verify_package(row, roster)
        if not played:
            raise Refused("witness-playback-missing", str(row.get("id") or ""))
        with self.lock:
            pending = self.pending.pop(str(token or ""), None)
            if pending is None:
                raise Refused("witness-audition-missing", str(row.get("id") or ""))
            if time.time() - float(pending.get("at") or 0) > PENDING_SECONDS:
                raise Refused("witness-audition-expired", str(row.get("id") or ""))
        line = str(pending["line"])
        made = voice.render(str(row["id"]), line)
        binding = self._binding(row, made, line)
        if binding != pending["binding"]:
            raise Refused("witness-audition-stale", str(row.get("id") or ""))
        seconds = float(binding["audio"].get("seconds") or 0)
        claimed = max(0.0, float(played_seconds or 0))
        if seconds and claimed < seconds * 0.8:
            raise Refused("witness-playback-short", f"{claimed:.2f}/{seconds:.2f}")
        self._retain(binding)
        entry = self.sign({
            "schema": SCHEMA,
            "owner": self.owner,
            "act": "heard-and-confirmed",
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "playback": {"claimed": True, "seconds": round(claimed, 3)},
            **binding,
        })
        with self.lock:
            self.entries.append(entry)
            self._save()
        facts = self.verify(entry)
        return {"ok": True, "state": "witnessed", "witness_digest": facts["witness_digest"],
                "signers": facts["signers"], "owner": self.owner, "civilian": binding["civilian"],
                "voice": binding["voice"], "audio": binding["audio"], "line": line,
                "package_identity": row.get("package_identity", ""), "at": entry["at"]}

    def entry_state(self, row: dict, entry: dict | None, voice=None, roster=None) -> dict:
        if not entry:
            return {"status": "unwitnessed", "detail": "no owner witness"}
        try:
            self.verify(entry)
        except Refused as error:
            return {"status": "refused", "code": error.code, "detail": error.detail}
        current = voice.profile(str(row["id"]))["id"] if voice else str(row["id"])
        if entry.get("civilian", {}).get("package_digest") != row.get("package_digest"):
            return {"status": "stale", "detail": "package changed since the witness"}
        if entry.get("civilian", {}).get("package_identity") != row.get("package_identity"):
            return {"status": "stale", "detail": "package identity changed since the witness"}
        if entry.get("voice", {}).get("profile") != current:
            return {"status": "stale", "detail": "voice profile changed since the witness"}
        if entry.get("voice", {}).get("baseline_digest") != self.baseline_digest:
            return {"status": "stale", "detail": "voice baseline changed since the witness"}
        if entry.get("voice", {}).get("voice_code_digest") != VOICE_CODE_DIGEST:
            return {"status": "stale", "detail": "voice implementation changed since the witness"}
        if entry.get("text_digest") != _b3(dialin.witness_line(row).encode("utf-8")):
            return {"status": "stale", "detail": "witness line changed since the witness"}
        playback = entry.get("playback") or {}
        audio = entry.get("audio") or {}
        if playback.get("claimed") is not True or float(playback.get("seconds") or 0) < float(audio.get("seconds") or 0) * 0.8:
            return {"status": "stale", "detail": "playback claim is missing or too short"}
        try:
            self._check_artifact(audio, entry.get("voice") or {}, str(entry.get("line") or ""))
        except Refused as error:
            return {"status": "stale", "detail": error.detail or error.code}
        retained_audio = pathlib.Path(str(audio.get("retained_audio") or ""))
        if roster is not None:
            package_path = pathlib.Path(str(row.get("package") or ""))
            try:
                checked = roster.verify_package(package_path)
            except Exception as error:
                return {"status": "stale", "detail": f"package no longer verifies: {error}"}
            if checked.get("digest") != row.get("package_digest") or checked.get("identity") != row.get("package_identity"):
                return {"status": "stale", "detail": "package bytes changed since the witness"}
        return {"status": "witnessed", "witness_digest": entry.get("witness_digest"),
                "at": entry.get("at", ""), "owner": entry.get("owner", ""),
                "audio_digest": audio.get("audio_digest", ""),
                "receipt_digest": audio.get("receipt_digest", ""),
                "retained_audio": str(retained_audio), "profile": current}

    def state(self, rows: list[dict], voice=None, roster=None) -> dict:
        civilians = [row for row in rows if row.get("kind") != "human"]
        with self.lock:
            snapshot = list(self.entries)
        entries: dict[str, dict] = {}
        for row in civilians:
            latest = None
            for entry in reversed(snapshot):
                if entry.get("civilian", {}).get("id") == row.get("id"):
                    latest = entry
                    break
            entries[str(row.get("id"))] = self.entry_state(row, latest, voice, roster)
        witnessed = sum(1 for row in entries.values() if row["status"] == "witnessed")
        ledger = _b3(_canon(snapshot))
        return {"schema": SCHEMA, "owner": self.owner, "required": len(civilians),
                "witnessed": witnessed, "remaining": len(civilians) - witnessed,
                "entries": entries, "ledger_digest": ledger,
                "ledger_state": "held" if not self.issues else "refused",
                "issues": list(self.issues)}
