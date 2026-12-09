import base64
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import spectrogram_voice
import voice

EXPECTED = [
    "cua-chat", "cua-2", "cua-3", "cua-4", "assistant", "alacrity",
    "buffy", "qwen", "whisper", "ash", "bram", "civilian",
]
profiles = json.loads((ROOT / "voice_profiles.json").read_text(encoding="utf-8"))
table = profiles["profiles"]
assert profiles["engine"]["name"] == "spectrogram", profiles["engine"]
assert len(table) == 12, len(table)
assert set(table) == set(EXPECTED), sorted(set(table) ^ set(EXPECTED))
assert not hasattr(voice, "SapiEngine")
assert not hasattr(voice, "PiperEngine")
assert not hasattr(voice, "PIPER_MODEL")

baseline = json.loads((ROOT / "voice_baseline.json").read_text(encoding="utf-8"))
assert baseline["schema"] == "popit.voice-baseline/3", baseline.get("schema")
assert baseline["source"]["path"] == "brass-meridian/src/audio.ts", baseline["source"]
assert baseline["source"]["hum_hz"] == 46, baseline["source"]
assert baseline["source"]["lowpass_hz"] == 180, baseline["source"]
assert spectrogram_voice.HUM == 46.0
assert spectrogram_voice.LOWPASS == 180.0
assert spectrogram_voice.BASELINE["source"]["path"] == "brass-meridian/src/audio.ts"

out = ROOT / "runlogs" / "voice" / "spectrogram-test"
out.mkdir(parents=True, exist_ok=True)
service = voice.VoiceService(play=False)
assert service.default_engine == "spectrogram", service.default_engine
assert set(service.engines) == {"spectrogram"}, sorted(service.engines)
digests = {}
try:
    for name in EXPECTED:
        profile = service.profile(name)
        assert profile.get("engine") == "spectrogram", (name, profile.get("engine"))
        assert "model" not in profile, name
        made = service.render(name, "The lane is clear.")
        body = made["audio"]
        assert body[:4] == b"RIFF", (name, body[:4])
        assert body[8:12] == b"WAVE", (name, body[8:12])
        assert made["engine"] == "spectrogram", (name, made["engine"])
        assert made["profile"] == name, (name, made["profile"])
        assert made["digest"].startswith("blake3:"), (name, made["digest"])
        assert made["bytes"] == len(body), (name, made["bytes"], len(body))

        payload = service.phone_payload(name, "The lane is clear.", task_id="task-voice")
        assert payload["state"] == "rendered", (name, payload["state"])
        assert payload["route"] == "/api/toast/phone/hear", payload["route"]
        assert payload["engine"] == "spectrogram", (name, payload["engine"])
        assert payload["profile"] == name, (name, payload["profile"])
        assert payload["audio_mime"] == "audio/wav", payload["audio_mime"]
        audio = base64.b64decode(payload["audio_b64"])
        assert audio[:4] == b"RIFF" and audio[8:12] == b"WAVE", name
        assert payload["digest"] == made["digest"], (name, payload["digest"], made["digest"])
        assert payload["bytes"] == len(audio), (name, payload["bytes"], len(audio))

        direct = spectrogram_voice.synthesize({"id": name, **profile}, "The lane is clear.",
                                              out / f"{name}.wav")
        assert direct["engine"] == "spectrogram", (name, direct["engine"])
        assert direct["digest"] == made["digest"], (name, direct["digest"], made["digest"])
        assert direct["baseline"]["source"] == "brass-meridian/src/audio.ts", direct["baseline"]
        assert direct["baseline"]["corpus_digest"] == baseline["corpus"]["digest"], direct["baseline"]
        digests[name] = made["digest"]

    assert len(set(digests.values())) == 12, digests
    print("spectrogram voices ok", len(digests), "distinct", len(set(digests.values())))
finally:
    service.stop()
