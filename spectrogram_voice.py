from __future__ import annotations
import io, json, pathlib, wave
import numpy as np
from voice_config import BASELINE, BASELINE_PATH, HUM, LOWPASS, RATE, VoiceRefusal, _b3, _refuse
from voice_model import _voice
from voice_frames import _frames_for, _normalize, _resynthesize
def _receipt(profile, text, target, pcm, audio, frames, voice):
    voice_type = str(profile.get("id") or profile.get("voice_type") or profile.get("label") or "civilian")
    body = {
        "schema": "popit.voice-receipt/2",
        "engine": "spectrogram",
        "voice_type": voice_type,
        "profile_label": profile.get("label") or "",
        "text": str(text),
        "text_digest": _b3(str(text).encode("utf-8")),
        "content_digest": _b3(pcm),
        "audio_digest": _b3(audio),
        "sample_rate": RATE,
        "channels": 1,
        "sample_width": 2,
        "frames": frames,
        "seconds": round(frames / RATE, 4),
        "baseline": {"path": str(BASELINE_PATH), "digest": _b3(BASELINE_PATH.read_bytes()),
                     "schema": BASELINE.get("schema"), "source": BASELINE["source"]["path"],
                     "hum_hz": HUM, "lowpass_hz": LOWPASS,
                     "corpus_digest": BASELINE["corpus"]["digest"],
                     "corpus_voice": voice.get("corpus_voice") or voice.get("name"),
                     "corpus_voice_b": voice.get("corpus_voice_b") or "",
                     "blend": round(float(voice.get("blend", 0) or 0), 6),
                     "f0_hz": round(float(voice.get("f0", 0) or 0), 3),
                     "formant_scale": round(float(voice.get("shift", 1) or 1), 6),
                     "source_reference": voice.get("source_reference"), "model": voice.get("model"),
                     "speaker": voice.get("speaker"),
                     "capture_digests": [row["digest"] for row in BASELINE["captures"]["tone_captures"]]},
        "legacy": {"engine": "spectrogram", "model": None, "refused": False},
    }
    body["receipt_digest"] = _b3(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    return body
def synthesize(profile, text, target):
    _refuse(profile)
    if not str(text or "").strip():
        raise VoiceRefusal("empty-text-refused", "a non-empty utterance is required")
    target = pathlib.Path(target)
    voice = _voice(profile)
    samples = _normalize(_resynthesize(_frames_for(text, voice), voice["seed"]))
    pcm = np.clip(samples, -1.0, 1.0)
    pcm_bytes = (pcm * 32767.0).astype(np.int16).tobytes()
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes(pcm_bytes)
    audio = buffer.getvalue()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(audio)
    receipt = _receipt(profile, text, target, pcm_bytes, audio, len(pcm), voice)
    receipt["digest"] = receipt["content_digest"]
    receipt["audio_path"] = str(target)
    receipt_path = target.with_name(target.stem + ".receipt.json")
    receipt["receipt_path"] = str(receipt_path)
    receipt_path.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return receipt
def verify_receipt(receipt_path, audio_path=None):
    receipt_path = pathlib.Path(receipt_path)
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    target = pathlib.Path(audio_path or receipt["audio_path"])
    raw = target.read_bytes()
    with wave.open(str(target), "rb") as handle:
        pcm = handle.readframes(handle.getnframes())
        rate = handle.getframerate()
    core = {key: value for key, value in receipt.items()
            if key not in ("receipt_digest", "digest", "audio_path", "receipt_path")}
    receipt_ok = receipt.get("receipt_digest") == _b3(json.dumps(core, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    return {"ok": receipt.get("content_digest") == _b3(pcm) and receipt.get("audio_digest") == _b3(raw)
            and rate == receipt.get("sample_rate") and bool(receipt.get("voice_type")) and receipt_ok,
            "voice_type": receipt.get("voice_type"), "content_digest": receipt.get("content_digest"),
            "audio_digest": receipt.get("audio_digest"), "path": str(target)}
