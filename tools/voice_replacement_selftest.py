"""Prove the civilian spectrogram replacement over the real roster."""
from __future__ import annotations
import json, pathlib, sys, wave
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from blake3 import blake3
from voice_roster import load_roster
from spectrogram_voice import VoiceRefusal, synthesize, verify_receipt

OUT = ROOT / "runlogs/voice-replacement"
REPEAT = OUT / "repeat"
TEXT = "The lane is clear. Please walk. I will tell you when to stop."
LEGACY_ENGINES = ["sapi", "windows-sapi", "piper", "espeak", "festival", "azure", "coqui", "vits", "tortoise", "bark", "xtts", "legacy-tts"]
LEGACY_MODELS = [".onnx", ".pt", ".pth", ".ckpt", ".bin", ".safetensors", ".piper", ".gguf"]

def b3(data: bytes) -> str:
    return "blake3:" + blake3(data).hexdigest()

def wav_digest(path: pathlib.Path) -> tuple[str, int, int, float, float, float]:
    raw = path.read_bytes()
    with wave.open(str(path), "rb") as handle:
        pcm = handle.readframes(handle.getnframes())
        rate = handle.getframerate()
        channels = handle.getnchannels()
        frames = handle.getnframes()
    import array, math
    values = array.array("h")
    values.frombytes(pcm)
    peak = max((abs(value) for value in values), default=0) / 32768.0
    rms = math.sqrt(sum(value * value for value in values) / max(1, len(values))) / 32768.0
    return b3(pcm), rate, channels, round(peak, 6), round(20 * math.log10(max(rms, 1e-9)), 2), round(frames / rate, 4)

failures: list[dict] = []
roster = load_roster()
coverage = roster["coverage"]
outputs = []
for row in roster["rows"]:
    voice_type = row["voice_type"]
    profile = dict(row["profile"])
    profile["id"] = voice_type
    try:
        first = synthesize(profile, TEXT, OUT / f"{voice_type}.wav")
        second = synthesize(profile, TEXT, REPEAT / f"{voice_type}.wav")
        first_pcm, first_rate, first_channels, peak, rms_dbfs, seconds = wav_digest(pathlib.Path(first["audio_path"]))
        second_pcm, second_rate, second_channels, second_peak, second_rms_dbfs, second_seconds = wav_digest(pathlib.Path(second["audio_path"]))
        verified = verify_receipt(first["receipt_path"], first["audio_path"])
        same_bytes = pathlib.Path(first["audio_path"]).read_bytes() == pathlib.Path(second["audio_path"]).read_bytes()
        record = {
            "voice_type": voice_type, "label": row["label"], "path": first["audio_path"],
            "video": False, "rate": first_rate, "channels": first_channels,
            "peak": peak, "rms_dbfs": rms_dbfs, "seconds": seconds, "second_peak": second_peak,
            "second_rms_dbfs": second_rms_dbfs, "second_seconds": second_seconds,
            "content_digest": first["content_digest"], "audio_digest": first["audio_digest"],
            "receipt_digest": first["receipt_digest"], "receipt_voice_type": first["voice_type"],
            "verified": verified["ok"], "repeat_content_digest": second["content_digest"],
            "repeat_audio_digest": second["audio_digest"], "same_bytes": same_bytes,
            "same_content": first["content_digest"] == second["content_digest"],
            "same_audio": first["audio_digest"] == second["audio_digest"],
        }
        outputs.append(record)
        if not (verified["ok"] and same_bytes and record["same_content"] and record["same_audio"] and first["voice_type"] == voice_type and peak > 0.01 and rms_dbfs > -60.0):
            failures.append({"voice_type": voice_type, "reason": "verification or determinism failed", "record": record})
    except Exception as error:
        failures.append({"voice_type": voice_type, "reason": type(error).__name__, "detail": str(error)})

legacy_refusals = []
for engine in LEGACY_ENGINES:
    try:
        synthesize({"id": "legacy", "engine": engine}, TEXT, OUT / f"legacy-{engine}.wav")
        failures.append({"legacy": engine, "reason": "engine was accepted"})
        legacy_refusals.append({"kind": "engine", "name": engine, "refused": False})
    except VoiceRefusal as error:
        legacy_refusals.append({"kind": "engine", "name": engine, "refused": True, "code": error.code})
        if error.code != "legacy-engine-refused":
            failures.append({"legacy": engine, "reason": error.code})
for suffix in LEGACY_MODELS:
    model = f"voice-model{suffix}"
    try:
        synthesize({"id": "legacy", "engine": "spectrogram", "model_path": model}, TEXT, OUT / f"legacy-model{suffix}.wav")
        failures.append({"legacy_model": model, "reason": "model was accepted"})
        legacy_refusals.append({"kind": "model", "name": model, "refused": False})
    except VoiceRefusal as error:
        legacy_refusals.append({"kind": "model", "name": model, "refused": True, "code": error.code})
        if error.code != "legacy-model-refused":
            failures.append({"legacy_model": model, "reason": error.code})

determinism = [
    {"voice_type": row["voice_type"], "content_digest": row["content_digest"], "audio_digest": row["audio_digest"],
     "same_bytes": row["same_bytes"]}
    for row in outputs
]
determinism_digest = b3(json.dumps(sorted(determinism, key=lambda row: row["voice_type"]), sort_keys=True, separators=(",", ":")).encode("utf-8"))
covered = len(outputs)
total = len(roster["rows"])
uncovered = sorted({row["voice_type"] for row in roster["rows"]} - {row["voice_type"] for row in outputs})
if covered != total or uncovered:
    failures.append({"coverage": {"covered": covered, "total": total, "uncovered": uncovered}})
if any(not row["refused"] for row in legacy_refusals):
    failures.append({"legacy_refusals": [row for row in legacy_refusals if not row["refused"]]})

report = {
    "schema": "popit.voice-replacement-selftest/1",
    "roster_source": roster["source"],
    "text": TEXT,
    "coverage": {"covered": covered, "total": total, "uncovered": uncovered},
    "determinism": {"all_identical": all(row["same_bytes"] and row["same_content"] and row["same_audio"] for row in outputs),
                    "digest": determinism_digest, "outputs": determinism},
    "legacy_refusals": legacy_refusals,
    "legacy_refusal_count": len(legacy_refusals),
    "outputs_read": outputs,
    "failures": failures,
}
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "selftest.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(json.dumps({"coverage": report["coverage"], "determinism": report["determinism"]["digest"],
                  "all_identical": report["determinism"]["all_identical"],
                  "legacy_refusals": len(legacy_refusals), "outputs": len(outputs),
                  "failures": failures[:8]}, indent=2, ensure_ascii=False))
raise SystemExit(0 if not failures and covered == total and not uncovered else 1)
