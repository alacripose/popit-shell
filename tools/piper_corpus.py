import json, math, pathlib, wave
import numpy as np
from blake3 import blake3
ROOT = pathlib.Path(__file__).resolve().parent.parent
PHRASE = ROOT / "runlogs/voice-reference/piper-phrase.txt"
RATE, N_FFT, HOP = 16000, 512, 256
WIN = np.hanning(N_FFT)
FREQS = np.fft.rfftfreq(N_FFT, 1.0 / RATE)
MODELS = {
 "en_US-libritts_r-medium": "models/piper-corpus",
 "en_US-lessac-medium": "models/piper-corpus",
 "en_US-ryan-medium": "models/piper-corpus",
 "en_US-hfc_female-medium": "models/piper-corpus",
 "en_US-hfc_male-medium": "models/piper-corpus",
 "en_US-joe-medium": "models/piper-corpus",
 "en_GB-alba-medium": "models/piper-corpus",
 "en_GB-jenny_dioco-medium": "models/piper-corpus",
 "en_US-amy-medium": "models",
}
REFS = [{"id": f"libritts_r-s{speaker}", "model": "en_US-libritts_r-medium", "speaker": speaker,
         "path": ROOT / f"runlogs/piper-corpus/libritts_r-s{speaker}.wav"} for speaker in range(0, 826, 75)]
REFS += [{"id": f"single-{name}", "model": name, "speaker": 0,
          "path": ROOT / f"runlogs/piper-corpus/single-{name}.wav"}
         for name in ("en_US-lessac-medium", "en_US-ryan-medium", "en_US-hfc_female-medium",
                      "en_US-hfc_male-medium", "en_US-joe-medium", "en_GB-alba-medium",
                      "en_GB-jenny_dioco-medium")]
REFS.append({"id": "amy-medium", "model": "en_US-amy-medium", "speaker": 0,
             "path": ROOT / "runlogs/voice-reference/piper-amy.wav"})
def b3(data):
    return "blake3:" + blake3(data).hexdigest()
def bfile(path):
    return b3(path.read_bytes())
def read_wav(path):
    with wave.open(str(path), "rb") as handle:
        rate, channels, width, count = handle.getframerate(), handle.getnchannels(), handle.getsampwidth(), handle.getnframes()
        raw = handle.readframes(count)
    if width != 2 or channels != 1:
        raise SystemExit(f"{path}: expected mono 16-bit")
    return rate, np.frombuffer(raw, dtype=np.int16).astype(np.float64) / 32768.0
def resample(samples, source_rate, target_rate):
    if source_rate == target_rate:
        return samples
    count = int(round(len(samples) * target_rate / source_rate))
    return np.interp(np.arange(count) * source_rate / target_rate, np.arange(len(samples)), samples)
def frames(samples):
    if len(samples) < N_FFT:
        samples = np.pad(samples, (0, N_FFT - len(samples)))
    count = 1 + (len(samples) - N_FFT) // HOP
    return samples[np.arange(N_FFT)[None, :] + HOP * np.arange(count)[:, None]]
def envelope(magnitude, selected):
    if int(np.sum(selected)) < 4:
        selected = np.ones(len(magnitude), dtype=bool)
    mean = np.log(np.maximum(magnitude[selected], 1e-9)).mean(axis=0)
    linear = np.exp(mean - float(np.max(mean)))
    window = np.hanning(9)
    linear = np.convolve(linear, window / max(float(window.sum()), 1e-9), mode="same")
    ceiling = float(np.percentile(linear, 99))
    return np.maximum(linear / max(ceiling, 1e-9), 0.0)
def estimate_f0(samples):
    values = []
    for start in range(0, max(0, len(samples) - 1024) + 1, 512):
        chunk = samples[start:start + 1024]
        if float(np.sqrt(np.mean(chunk * chunk))) < 0.01:
            continue
        chunk = chunk - float(chunk.mean())
        correlation = np.correlate(chunk, chunk, "full")[1023:]
        low, high = int(RATE / 400.0), min(int(RATE / 70.0), len(correlation) - 1)
        if high <= low:
            continue
        lag = low + int(np.argmax(correlation[low:high]))
        if correlation[lag] > 0:
            values.append(RATE / lag)
    return values
def analyze(spec):
    path = spec["path"]
    rate, samples = read_wav(path)
    native = len(samples) / rate
    samples = resample(samples, rate, RATE)
    matrix = frames(samples)
    rms = np.sqrt(np.mean(matrix * matrix, axis=1))
    signs = np.signbit(matrix).astype(np.int8)
    zcr = np.mean(np.abs(np.diff(signs, axis=1)), axis=1)
    voiced = (rms > max(0.008, float(np.percentile(rms, 30)) * 0.4)) & (zcr < 0.18)
    if int(np.sum(voiced)) < 8:
        voiced = rms > max(0.008, float(np.max(rms)) * 0.08)
    magnitude = np.abs(np.fft.rfft(matrix * WIN, axis=1))
    voiced_env = envelope(magnitude, voiced)
    noise_env = envelope(magnitude, ~voiced)
    f0s = estimate_f0(samples)
    f0 = float(np.median(f0s)) if f0s else 0.0
    f0_low = float(np.percentile(f0s, 10)) if f0s else 0.0
    f0_high = float(np.percentile(f0s, 90)) if f0s else 0.0
    centroid = float(np.sum(magnitude[voiced] * FREQS[None, :]) / max(float(np.sum(magnitude[voiced])), 1e-9)) if int(np.sum(voiced)) else 0.0
    peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
    rms_all = float(np.sqrt(np.mean(samples * samples))) if len(samples) else 0.0
    voiced_energy = float(np.mean(rms[voiced])) if int(np.sum(voiced)) else 0.0
    noise_energy = float(np.mean(rms[~voiced])) if int(np.sum(~voiced)) else 0.0
    formant_scale = max(0.86, min(1.16, (centroid / 1200.0) ** 0.20)) if centroid else 1.0
    breath = max(0.02, min(0.15, 0.02 + 0.15 * min(1.0, noise_energy / max(voiced_energy, 1e-6))))
    vp = [round(float(value), 6) for value in voiced_env]
    np_ = [round(float(value), 6) for value in noise_env]
    return {"id": spec["id"], "model": spec["model"], "speaker": spec["speaker"],
            "path": str(path.relative_to(ROOT)).replace("\\", "/"), "bytes": path.stat().st_size,
            "digest": bfile(path), "source_rate": rate, "rate": RATE, "channels": 1,
            "sample_width": 2, "frames": len(samples), "native_seconds": round(native, 4),
            "seconds": round(len(samples) / RATE, 4), "peak_dbfs": round(20 * math.log10(max(peak, 1e-9)), 2),
            "rms_dbfs": round(20 * math.log10(max(rms_all, 1e-9)), 2),
            "f0_median_hz": round(f0, 3), "f0_p10_hz": round(f0_low, 3), "f0_p90_hz": round(f0_high, 3),
            "centroid_hz": round(centroid, 2), "voiced_ratio": round(float(np.mean(voiced)), 4),
            "formant_scale": round(formant_scale, 5), "breath": round(breath, 5),
            "envelope_voiced": vp, "envelope_unvoiced": np_,
            "envelope_voiced_digest": b3(json.dumps(vp, separators=(",", ":")).encode("utf-8")),
            "envelope_unvoiced_digest": b3(json.dumps(np_, separators=(",", ":")).encode("utf-8"))}
