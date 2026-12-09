from __future__ import annotations
import math
import numpy as np
from voice_config import FREQS, RATE, N_FFT, HUM, NOISE, PAUSES, VOWELS, VOICE_BANK, VoiceRefusal, _clamp, _seed
def _voice(profile):
    if not isinstance(profile, dict):
        raise VoiceRefusal("invalid-profile", "profile must be an object")
    name = str(profile.get("id") or profile.get("voice_type") or profile.get("label") or "civilian")
    spec = VOICE_BANK.get(name)
    corpus = name
    corpus_b = ""
    if not isinstance(spec, dict):
        # A wide dial-in roster is authored by name, not by hand for every row.
        # Resolve its deterministic corpus voice here; the name remains the
        # identity in the receipt, while the corpus row supplies the spectral
        # envelope and speaker evidence.
        corpus = str(profile.get("corpus_voice") or "").strip()
        spec = VOICE_BANK.get(corpus)
        corpus_b = str(profile.get("corpus_voice_b") or "").strip()
    if not isinstance(spec, dict):
        raise VoiceRefusal("voice-baseline-uncovered", f"{name!r} has no Piper corpus profile")
    if corpus_b == corpus:
        corpus_b = ""
    spec_b = VOICE_BANK.get(corpus_b) if corpus_b else None
    try:
        voiced = np.asarray(spec["envelope_voiced"], dtype=np.float64)
        unvoiced = np.asarray(spec["envelope_unvoiced"], dtype=np.float64)
        f0 = float(spec["f0_hz"])
    except (KeyError, TypeError, ValueError) as error:
        raise VoiceRefusal("voice-baseline-invalid", f"{name}: {error}") from error
    if len(voiced) != len(FREQS) or len(unvoiced) != len(FREQS):
        raise VoiceRefusal("voice-envelope-shape", f"{name}: expected {len(FREQS)} bins")
    if isinstance(spec_b, dict):
        try:
            voiced_b = np.asarray(spec_b["envelope_voiced"], dtype=np.float64)
            unvoiced_b = np.asarray(spec_b["envelope_unvoiced"], dtype=np.float64)
            f0_b = float(spec_b["f0_hz"])
            breath_b = float(spec_b.get("breath") or .04)
        except (KeyError, TypeError, ValueError) as error:
            raise VoiceRefusal("voice-baseline-invalid", f"{corpus_b}: {error}") from error
        if len(voiced_b) != len(FREQS) or len(unvoiced_b) != len(FREQS):
            raise VoiceRefusal("voice-envelope-shape", f"{corpus_b}: expected {len(FREQS)} bins")
        weight = _clamp(float(profile.get("blend", .2) or .2), .12, .45)
        voiced = (1.0 - weight) * voiced + weight * voiced_b
        unvoiced = (1.0 - weight) * unvoiced + weight * unvoiced_b
        f0 = (1.0 - weight) * f0 + weight * f0_b
        breath = (1.0 - weight) * float(spec.get("breath") or .04) + weight * breath_b
    else:
        weight = 0.0
        breath = float(spec.get("breath") or .04)
    f0 *= _clamp(float(profile.get("f0_scale", 1) or 1), .72, 1.38)
    if not 70.0 <= f0 <= 400.0:
        raise VoiceRefusal("voice-f0-invalid", f"{name}: {f0}")
    shift = _clamp(float(spec.get("formant_scale") or 1.0)
                   * _clamp(float(profile.get("formant_scale", 1) or 1), .82, 1.2), .7, 1.4)
    return {"name": name, "corpus_voice": corpus, "corpus_voice_b": corpus_b if isinstance(spec_b, dict) else "",
            "blend": round(weight, 6), "f0": f0,
            "rate": _clamp(1.0 - .03 * float(profile.get("rate", 0) or 0), .65, 1.5),
            "shift": shift, "breath": _clamp(breath, .01, .2),
            "envelope_voiced": voiced, "envelope_unvoiced": unvoiced,
            "source_reference": spec.get("source_reference"), "model": spec.get("model"),
            "speaker": spec.get("speaker"), "seed": _seed(name)}

def _formant_gain(freq, formants, shift):
    gain = 0.0
    for index, centre in enumerate(formants):
        width = (90.0, 130.0, 180.0)[index]
        distance = (freq - centre * shift) / width
        gain += math.exp(-.5 * distance * distance) / (1.0 + index * .6)
    return gain
def _envelope(env, frequency):
    return float(np.interp(frequency, FREQS, env))
def _magnitude(char, voice):
    mag = np.zeros_like(FREQS)
    mag += .0007 * np.exp(-.5 * ((FREQS - HUM) / 14.0) ** 2)
    mag += .0003 * np.exp(-.5 * ((FREQS - HUM * 2.0) / 18.0) ** 2)
    lower = char.lower()
    if lower in VOWELS:
        formants, gain = VOWELS[lower]
        for harmonic in range(1, 80):
            frequency = voice["f0"] * harmonic
            if frequency > min(6200.0, RATE / 2.0):
                break
            envelope = _envelope(voice["envelope_voiced"], frequency)
            formant = _formant_gain(frequency, formants, voice["shift"])
            amplitude = (.10 * envelope + .035 * formant + .006) / (harmonic ** .55)
            index = int(round(frequency / (RATE / N_FFT)))
            for offset, weight in ((-1, .35), (0, 1.0), (1, .35)):
                if 0 <= index + offset < len(mag):
                    mag[index + offset] += amplitude * weight * gain
        mag += voice["breath"] * .012 * voice["envelope_voiced"]
    elif lower in PAUSES:
        mag += .00015
    else:
        centre, width = NOISE.get(lower, (1800.0, 700.0))
        shape = .35 + .65 * np.exp(-.5 * ((FREQS - centre) / width) ** 2)
        mag += .11 * voice["envelope_unvoiced"] * shape
        if lower in "mnlr":
            for harmonic in range(1, 24):
                frequency = voice["f0"] * harmonic
                if frequency > 3200.0:
                    break
                index = int(round(frequency / (RATE / N_FFT)))
                if 0 <= index < len(mag):
                    mag[index] += .018 * _envelope(voice["envelope_voiced"], frequency) / (harmonic ** .4)
    shelf = 1.0 / (1.0 + (FREQS / 7000.0) ** 4)
    mag += .0003 * shelf
    peak = float(np.max(mag))
    return mag / peak if peak > 0 else mag
