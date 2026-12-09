from __future__ import annotations
import json, pathlib
from blake3 import blake3
ROOT = pathlib.Path(__file__).resolve().parent
BASELINE_PATH = ROOT / "voice_baseline.json"
class VoiceRefusal(ValueError):
    def __init__(self, code, detail):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail
try:
    BASELINE = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
except (OSError, json.JSONDecodeError) as error:
    raise VoiceRefusal("voice-baseline-unreadable", str(error)) from error
if BASELINE.get("schema") != "popit.voice-baseline/3":
    raise VoiceRefusal("voice-baseline-schema", str(BASELINE.get("schema")))
VOICE_BANK = BASELINE.get("voices")
if not isinstance(VOICE_BANK, dict) or not VOICE_BANK:
    raise VoiceRefusal("voice-baseline-empty", "no model-derived voices")
RATE = int(BASELINE["captures"]["selection"]["baseline_rate"])
N_FFT = int(BASELINE["spectrogram"]["n_fft"])
HOP = int(BASELINE["spectrogram"]["hop"])
import numpy as np
WIN = np.hanning(N_FFT)
FREQS = np.fft.rfftfreq(N_FFT, 1.0 / RATE)
HUM = float(BASELINE["source"]["hum_hz"])
LOWPASS = float(BASELINE["source"]["lowpass_hz"])
TARGET_DB = float(BASELINE["level_normalization"]["target_rms_dbfs"])
PEAK_CEILING = float(BASELINE["level_normalization"]["peak_ceiling"])
LEGACY_ENGINES = {"sapi", "windows-sapi", "piper", "espeak", "espeak-ng", "festival", "marytts",
                  "azure", "elevenlabs", "coqui", "vits", "tortoise", "bark", "xtts", "tacotron",
                  "wav2lip", "legacy-tts", "legacy", "voice-model"}
LEGACY_SUFFIXES = (".onnx", ".pt", ".pth", ".ckpt", ".bin", ".model", ".h5", ".pb", ".tflite",
                   ".safetensors", ".piper", ".voice", ".pkl", ".gguf")
VOWELS = {"a": ((730.0, 1090.0, 2440.0), 1.0), "e": ((530.0, 1840.0, 2480.0), .95),
          "i": ((270.0, 2290.0, 3010.0), .90), "o": ((570.0, 840.0, 2410.0), 1.0),
          "u": ((300.0, 870.0, 2240.0), .90), "y": ((300.0, 2200.0, 3000.0), .80)}
NOISE = {"s": (4200.0, 900.0), "sh": (3200.0, 800.0), "f": (2600.0, 700.0), "th": (2200.0, 700.0),
         "h": (1800.0, 800.0), "k": (1500.0, 500.0), "t": (2400.0, 600.0), "p": (900.0, 400.0),
         "b": (700.0, 400.0), "d": (1600.0, 500.0), "g": (1200.0, 500.0), "z": (3800.0, 900.0),
         "v": (1400.0, 500.0), "m": (300.0, 250.0), "n": (400.0, 300.0), "l": (500.0, 300.0),
         "r": (600.0, 350.0)}
PAUSES = " .,;:!?\n\t-"
def _b3(data):
    return "blake3:" + blake3(data).hexdigest()
def _seed(text):
    return int(blake3(text.encode("utf-8")).hexdigest()[:16], 16)
def _clamp(value, low, high):
    return max(low, min(high, value))
def _refuse(profile):
    if not isinstance(profile, dict):
        raise VoiceRefusal("invalid-profile", "profile must be an object")
    engine = str(profile.get("engine", "")).strip().lower()
    if engine != "spectrogram" or engine in LEGACY_ENGINES:
        raise VoiceRefusal("legacy-engine-refused", f"engine {engine or 'missing'!r} is not the spectrogram synthesizer")
    for key in ("model", "model_path", "voice_model", "voice_model_path", "checkpoint"):
        if profile.get(key):
            raise VoiceRefusal("legacy-model-refused", f"{key}={profile.get(key)!r} names a legacy voice model")
    for key in ("engine", "tts_engine", "voice_model"):
        value = str(profile.get(key, "")).strip().lower()
        if value in LEGACY_ENGINES:
            raise VoiceRefusal("legacy-engine-refused", f"{key}={value!r} names a legacy TTS engine")
