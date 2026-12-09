"""Witness every dial-in civilian through the real route and verify the ledger."""
from __future__ import annotations
import base64
import copy
import json
import pathlib
import sys
import shutil
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import civilian_features
import dialin
import dialin_witness
import envelope
import toast
import voice


class Archive:
    def __init__(self):
        self.events = []

    def add(self, *args, **kwargs):
        self.events.append((args, kwargs))


class Fake:
    witness_audition = toast.Toast.witness_audition
    witness_confirm = toast.Toast.witness_confirm

    def __init__(self, dialin_roster, voice_service, witness, archive):
        self.dialin = dialin_roster
        self.voice = voice_service
        self.witness = witness
        self.archive = archive
        self.port = 0
        self.window_token = "test-window"


def post(base, path, payload):
    request = urllib.request.Request(
        base + path, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8"))


class Fixture:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        if self.path.exists():
            shutil.rmtree(self.path)
        self.path.mkdir(parents=True)
        return self.path

    def __exit__(self, *args):
        return False


with Fixture(ROOT / "runlogs" / "witness" / "selftest-fixture") as temp:
    root = pathlib.Path(temp)
    civil_path = root / "civilians.json"
    civil_path.write_text(json.dumps({
        "schema": civilian_features.SCHEMA,
        "identities": {"keep": {"id": "keep", "name": "Keep"}},
    }) + "\n", encoding="utf-8")
    desk = civilian_features.CivilianDesk(civil_path)
    assert "keep" in desk.identities, desk.identities

    roster = dialin.CivilianDialin(root, play=False)
    rows = roster.bootstrap()
    nonhuman = [row for row in rows if row.get("kind") != "human"]
    assert len(nonhuman) == 53, len(nonhuman)
    assert (root / "dialin.json").exists(), sorted(path.name for path in root.iterdir())
    assert "keep" in civilian_features.CivilianDesk(civil_path).identities

    voice.ARTIFACTS = root / "artifacts"
    service = voice.VoiceService(play=False)
    publisher = root / "publisher"
    envelope.keygen(publisher / "publisher.key", publisher / "publisher.pem")
    publisher_public = (publisher / "publisher.pem").read_text(encoding="utf-8")
    trust = root / "envelope-trust.json"
    ledger = dialin_witness.WitnessLedger(
        root / "witness", publisher_key=publisher / "publisher.key",
        publisher_public=publisher_public, trust_path=trust, owner="test-harness")
    archive = Archive()
    fake = Fake(roster, service, ledger, archive)
    server = toast.serve(fake, port=0)
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        status, reply = post(base, "/api/toast/dialin/audition", {"id": "missing"})
        assert status == 409 and reply["refused"]["code"] == "civilian-unknown", (status, reply)
        owner = next(row for row in rows if row.get("kind") == "human")
        status, reply = post(base, "/api/toast/dialin/audition", {"id": owner["id"]})
        assert status == 409 and reply["refused"]["code"] == "witness-human", (status, reply)

        auditions = []
        records = []
        for row in nonhuman:
            status, heard = post(base, "/api/toast/dialin/audition", {"id": row["id"]})
            assert status == 200 and heard.get("ok"), (row["id"], status, heard)
            audio = base64.b64decode(heard["audio_b64"])
            assert audio[:4] == b"RIFF" and audio[8:12] == b"WAVE", row["id"]
            assert heard["bytes"] == len(audio) and heard["bytes"] > 1000, (row["id"], heard["bytes"])
            assert heard["engine"] == "spectrogram" and heard["corpus_voice"], row["id"]
            assert heard["digest"].startswith("blake3:")
            status, confirmed = post(base, "/api/toast/dialin/witness",
                                     {"id": row["id"], "token": heard["witness_token"],
                                      "played": True, "played_seconds": heard["seconds"]})
            assert status == 200 and confirmed.get("ok"), (row["id"], status, confirmed)
            assert confirmed["audio"].get("retained_audio") and confirmed["audio"].get("retained_receipt"), confirmed
            assert len(confirmed["signers"]) == 2, confirmed
            assert confirmed["signers"][0] != confirmed["signers"][1], confirmed
            assert confirmed["witness_digest"].startswith("blake3:")
            auditions.append(heard)
            records.append(confirmed)
        assert len({row["digest"] for row in auditions}) == 53
        assert len(ledger.entries) == 53
        state = ledger.state(rows, service, roster)
        assert state["required"] == 53 and state["witnessed"] == 53 and state["remaining"] == 0, state
        assert all(item["status"] == "witnessed" for item in state["entries"].values()), state
        desk_state = toast.Toast._dialin_state(fake)
        assert desk_state["witness"]["witnessed"] == 53, desk_state["witness"]
        assert desk_state["witness"]["remaining"] == 0, desk_state["witness"]
        for entry in ledger.entries:
            assert ledger.verify(entry)["ok"]

        reloaded = dialin_witness.WitnessLedger(
            root / "witness", publisher_key=publisher / "publisher.key",
            publisher_public=publisher_public, trust_path=trust, owner="test-harness")
        assert len(reloaded.entries) == 53 and not reloaded.issues, reloaded.issues
        assert all(reloaded.verify(entry)["ok"] for entry in reloaded.entries)

        tampered = copy.deepcopy(ledger.entries[0])
        tampered["audio"]["audio_digest"] = "blake3:00"
        try:
            ledger.verify(tampered)
        except dialin_witness.Refused as error:
            assert error.code in ("witness-digest", "witness-signature", "witness-untrusted"), error.code
        else:
            raise AssertionError("tampered witness was accepted")

        receipt_path = pathlib.Path(ledger.entries[0]["audio"]["retained_receipt"])
        original_receipt = receipt_path.read_bytes()
        altered = json.loads(original_receipt)
        altered["text"] = "not the witnessed line"
        try:
            receipt_path.write_text(json.dumps(altered, indent=2, ensure_ascii=False) + chr(10), encoding="utf-8")
            tampered_state = ledger.entry_state(nonhuman[0], ledger.entries[0], service, roster)
            assert tampered_state["status"] == "stale", tampered_state
        finally:
            receipt_path.write_bytes(original_receipt)
        assert ledger.entry_state(nonhuman[0], ledger.entries[0], service, roster)["status"] == "witnessed"

        victim = nonhuman[-1]
        payload_path = pathlib.Path(victim["package"]) / "payload.bin"
        original_package = payload_path.read_bytes()
        status, heard = post(base, "/api/toast/dialin/audition", {"id": victim["id"]})
        assert status == 200 and heard.get("ok"), (victim["id"], status, heard)
        try:
            payload_path.write_bytes(original_package + bytes([10]))
            status, reply = post(base, "/api/toast/dialin/witness",
                                 {"id": victim["id"], "token": heard["witness_token"],
                                  "played": True, "played_seconds": heard["seconds"]})
            assert status == 409 and reply["refused"]["code"] in (
                "witness-package-changed", "witness-package-unverified"), (status, reply)
        finally:
            payload_path.write_bytes(original_package)
        assert ledger.entry_state(victim, ledger.entries[-1], service, roster)["status"] == "witnessed"

        stale = dict(nonhuman[0])
        stale["package_digest"] = "blake3:stale"
        assert ledger.entry_state(stale, ledger.entries[0], service, roster)["status"] == "stale"

        status, reply = post(base, "/api/toast/dialin/witness",
                             {"id": nonhuman[1]["id"], "token": "not-an-audition",
                              "played": True, "played_seconds": 1.0})
        assert status == 409 and reply["refused"]["code"] == "witness-audition-missing", (status, reply)
        assert any(args and args[0] == "event" and "witnessed" in args[1] for args, _ in archive.events)
        spectral = len({(item.get("corpus_voice"), item.get("corpus_voice_b"), item.get("blend"))
                        for item in auditions})
        evidence = {
            "schema": "popit.dialin-witness-selftest/1",
            "evidence_kind": "isolated-test",
            "owner": "test-harness",
            "civilians": len(nonhuman),
            "witnessed": state["witnessed"],
            "remaining": state["remaining"],
            "records": len(ledger.entries),
            "signers": confirmed["signers"],
            "ledger_digest": state["ledger_digest"],
            "route": base,
            "roster_path": str(roster.state_path),
            "voices": [
                {"id": row["id"], "profile": heard["profile"],
                 "corpus_voice": heard["corpus_voice"], "corpus_voice_b": heard.get("corpus_voice_b", ""),
                 "blend": heard.get("blend", 0), "f0_hz": heard["f0_hz"],
                 "formant_scale": heard.get("formant_scale", 0),
                 "audio_digest": heard["audio_digest"], "receipt_digest": heard["receipt_digest"],
                 "witness_digest": record["witness_digest"],
                 "signers": record["signers"]}
                for row, heard, record in zip(nonhuman, auditions, records)
            ],
            "spectral_identities": spectral,
        }
        assert evidence["spectral_identities"] == 53, evidence["spectral_identities"]
        target = ROOT / "runlogs" / "witness" / "selftest.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps({key: evidence[key] for key in (
            "civilians", "witnessed", "remaining", "records", "signers",
            "ledger_digest", "route", "roster_path")}, indent=2))
        print(f"evidence {target}")
    finally:
        server.shutdown()
        server.server_close()
        service.stop()
