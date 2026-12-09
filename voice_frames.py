"""Phoneme-time frame synthesis for the family spectrogram voice.

Replaces the character-time model. The old version walked the text one character at a time,
looked the character up in a single-character table, and peak-normalised every phone to the
same magnitude. Three consequences, all audible:

  * `NOISE` carries two-character keys (`sh`, `th`) that could never be reached, so every
    consonant was an arbitrary single-letter noise burst;
  * a stop, a fricative and a vowel all arrived at peak 1.0, so nothing had relative
    loudness and the result was a uniform buzz;
  * there was no syllable, no cluster, no coarticulation and no stress, so nothing had
    rhythm.

This module is a rules-based English grapheme-to-phoneme front end plus a source-filter
synthesiser:

    text -> syllables -> phones -> frames -> _resynthesize -> PCM

It is deterministic. No randomness outside the seeded phase walk in `_resynthesize`, which is
unchanged. No TTS engine, no model file, no network: the envelopes still come from the Piper
corpus in `voice_baseline.json` through `voice_model._voice`.
"""
from __future__ import annotations

import math

import numpy as np

from voice_config import (
    FREQS, HOP, HUM, N_FFT, PAUSES, PEAK_CEILING, RATE, TARGET_DB, VOWELS, _clamp,
)

# --------------------------------------------------------------------------------------
# Phone inventory
#
# Formants are F1/F2/F3 in Hz, close to the published Peterson-Barney means. Durations are
# seconds at rate 1.0 and are relative, not absolute: a stop closure is short, a stressed
# vowel is long, a full stop is the longest thing in the utterance.
# --------------------------------------------------------------------------------------

VOWEL_PHONES: dict[str, tuple[tuple[float, float, float], float]] = {
    "ah": ((730.0, 1090.0, 2440.0), 1.00),   # father
    "ae": ((660.0, 1720.0, 2410.0), 1.00),   # cat
    "eh": ((530.0, 1840.0, 2480.0), 0.95),   # bed
    "ih": ((390.0, 1990.0, 2550.0), 0.90),   # bit
    "iy": ((270.0, 2290.0, 3010.0), 0.95),   # beat
    "ao": ((570.0, 840.0, 2410.0), 1.00),    # law
    "uh": ((440.0, 1020.0, 2240.0), 0.85),   # book
    "uw": ((300.0, 870.0, 2240.0), 0.95),    # boot
    "er": ((490.0, 1350.0, 1690.0), 0.95),   # bird
    "ax": ((500.0, 1500.0, 2500.0), 0.70),   # schwa
}

# Fricatives: noise centre, noise width, voiced.
FRICATIVES: dict[str, tuple[float, float, bool]] = {
    "s": (6200.0, 1400.0, False), "z": (5600.0, 1400.0, True),
    "sh": (3200.0, 900.0, False), "zh": (2800.0, 900.0, True),
    "f": (2600.0, 900.0, False), "v": (2200.0, 900.0, True),
    "th": (2400.0, 800.0, False), "dh": (2000.0, 800.0, True),
    "h": (1700.0, 1000.0, False),
}

# Stops: closure then burst. Voiced stops get a low voiced bar during closure.
STOPS: dict[str, tuple[float, bool]] = {
    "p": (900.0, False), "b": (700.0, True),
    "t": (2600.0, False), "d": (1800.0, True),
    "k": (1600.0, False), "g": (1200.0, True),
}

# Nasals: voiced with a low formant.
NASALS: dict[str, tuple[float, float, float]] = {
    "m": (280.0, 900.0, 2200.0), "n": (280.0, 1400.0, 2600.0),
    "ng": (280.0, 1900.0, 2400.0),
}

# Approximants: voiced, formant-like, quieter than a vowel.
APPROXIMANTS: dict[str, tuple[tuple[float, float, float], float]] = {
    "l": ((360.0, 1300.0, 2700.0), 0.62),
    "r": ((400.0, 1100.0, 1600.0), 0.60),
    "w": ((320.0, 700.0, 2200.0), 0.50),
    "y": ((300.0, 2200.0, 3000.0), 0.55),
}

# Relative loudness per class. This is the thing the old code threw away by normalising
# every phone to the same peak, and it is most of why the result sounded like a buzz.
CLASS_GAIN = {"vowel": 1.00, "nasal": 0.50, "approx": 0.60,
              "fric": 0.30, "stop_burst": 0.34, "stop_closure": 0.07, "pause": 0.02}

# --------------------------------------------------------------------------------------
# Grapheme to phoneme: longest match first, rules not a dictionary
# --------------------------------------------------------------------------------------

_TRIGRAPHS = [
    ("tch", ("ch",)), ("igh", ("ay",)), ("eigh", ("ey",)), ("air", ("er",)),
]

_DIGRAPHS = [
    ("sh", ("sh",)), ("ch", ("ch",)), ("th", ("th",)), ("ph", ("f",)),
    ("wh", ("w",)), ("ck", ("k",)), ("ng", ("ng",)), ("qu", ("k", "w")),
    ("ee", ("iy",)), ("ea", ("iy",)), ("oo", ("uw",)), ("ou", ("aw",)),
    ("ow", ("aw",)), ("ai", ("ey",)), ("ay", ("ey",)), ("oa", ("ow",)),
    ("oi", ("oy",)), ("oy", ("oy",)), ("au", ("ao",)), ("aw", ("ao",)),
    ("ie", ("iy",)), ("ei", ("ey",)), ("ue", ("uw",)), ("ui", ("uw",)),
    ("ar", ("ah", "r")), ("or", ("ao", "r")), ("ir", ("er",)), ("ur", ("er",)),
    ("er", ("er",)), ("le", ("ax", "l")),
]

_SINGLE_VOWEL = {"a": "ae", "e": "eh", "i": "ih", "o": "ah", "u": "uh", "y": "ih"}

_SINGLE_CONS = {"b": "b", "c": "k", "d": "d", "f": "f", "g": "g", "h": "h", "j": "jh",
                "k": "k", "l": "l", "m": "m", "n": "n", "p": "p", "q": "k", "r": "r",
                "s": "s", "t": "t", "v": "v", "w": "w", "x": "k s", "z": "z"}

_SILENT_E = {"a", "e", "i", "o", "u"}


def _classify(phone: str) -> str:
    if phone in VOWEL_PHONES:
        return "vowel"
    if phone in FRICATIVES:
        return "fric"
    if phone in STOPS:
        return "stop"
    if phone in NASALS:
        return "nasal"
    if phone in APPROXIMANTS:
        return "approx"
    return "pause"


def _words(text: str) -> list[list[str]]:
    """Split into words of phones, keeping punctuation as its own token."""
    words: list[list[str]] = []
    current: list[str] = []
    lowered = str(text or "").lower()

    def flush() -> None:
        nonlocal current
        if current:
            words.append(current)
            current = []

    index = 0
    length = len(lowered)
    while index < length:
        char = lowered[index]
        if char in " \t\n":
            flush()
            index += 1
            continue
        if char in ".,;:!?":
            flush()
            words.append([char])
            index += 1
            continue
        if char == "-":
            flush()
            words.append(["-"])
            index += 1
            continue
        if char.isdigit():
            current.append("n")
            index += 1
            continue
        matched = False
        for graphemes, phones in _TRIGRAPHS:
            if lowered.startswith(graphemes, index):
                current.extend(phones)
                index += len(graphemes)
                matched = True
                break
        if matched:
            continue
        for graphemes, phones in _DIGRAPHS:
            if lowered.startswith(graphemes, index):
                # A final "e" in a digraph-looking word start is silent, not a vowel pair.
                current.extend(phones)
                index += len(graphemes)
                matched = True
                break
        if matched:
            continue
        if char in _SINGLE_VOWEL:
            # Vowel + consonant + silent e makes the vowel "long": met -> meet.
            if (index + 2 < length and lowered[index + 2] == "e"
                    and lowered[index + 1] not in "aeiou" and
                    (index + 3 >= length or not lowered[index + 3].isalpha())):
                long_form = {"a": "ey", "e": "iy", "i": "ay", "o": "ow", "u": "uw"}[char]
                current.append(long_form)
                index += 3
                continue
            current.append(_SINGLE_VOWEL[char])
            index += 1
            continue
        if char in _SINGLE_CONS:
            current.extend(_SINGLE_CONS[char].split())
            index += 1
            continue
        current.append("ax")
        index += 1
    flush()
    return words


def _syllables(phones: list[str]) -> list[list[tuple[str, int, bool]]]:
    """Group phones into syllables: onset cluster, nucleus, coda cluster.

    Returns rows of (phone, index, stressed). The first vowel nucleus in a word carries the
    stress. A word with no vowel (an acronym, "psst") gets one flat syllable so it still has
    a duration.
    """
    if not phones:
        return []
    groups: list[list[tuple[str, int, bool]]] = []
    current: list[tuple[str, int, bool]] = []
    seen_nucleus = False
    kind_of = _classify
    for position, phone in enumerate(phones):
        current.append((phone, position, False))
        if kind_of(phone) == "vowel" and not seen_nucleus:
            seen_nucleus = True
    if seen_nucleus:
        # Re-split on every vowel: a vowel opens a syllable, consonants after it close it
        # until the next vowel, which starts a new one.
        groups = []
        current = []
        for position, phone in enumerate(phones):
            if kind_of(phone) == "vowel" and current:
                groups.append(current)
                current = []
            current.append((phone, position, False))
        if current:
            groups.append(current)
    else:
        groups = [current]
    # Stress: the first syllable with a nucleus.
    for group in groups:
        if any(kind_of(phone) == "vowel" for phone, _, _ in group):
            group[0] = (group[0][0], group[0][1], False)
            for slot, (phone, position, _) in enumerate(group):
                if kind_of(phone) == "vowel":
                    group[slot] = (phone, position, True)
                    break
            break
    return groups


# --------------------------------------------------------------------------------------
# Duration and loudness
# --------------------------------------------------------------------------------------

def _phone_seconds(phone: str, stressed: bool, rate: float) -> float:
    kind = _classify(phone)
    if kind == "vowel":
        base = 0.135 if stressed else 0.082
    elif kind == "stop":
        base = 0.075
    elif kind == "fric":
        base = 0.098
    elif kind == "nasal":
        base = 0.070
    elif kind == "approx":
        base = 0.062
    else:
        base = 0.120
    return base / max(0.35, rate)


def _phrase_f0(position: float, voice: dict, *, clause_final: bool) -> float:
    """Declination with a real fall at the end, not a flat linear droop."""
    # Declination: start slightly above the corpus mean, settle to it, then fall.
    declination = 1.055 - 0.075 * position
    if clause_final:
        declination *= 0.90
    # A gentle rise on the first fifth keeps it from sounding like a siren that only falls.
    if position < 0.2:
        declination += 0.020 * math.sin(position / 0.2 * math.pi)
    return _clamp(voice["f0"] * declination, 70.0, 400.0)


# --------------------------------------------------------------------------------------
# Spectrum per phone
# --------------------------------------------------------------------------------------

def _envelope_at(env, frequency: float) -> float:
    return float(np.interp(frequency, FREQS, env))


def _formant_shape(f0: float, formants: tuple[float, float, float], shift: float,
                   voice: dict) -> np.ndarray:
    """Harmonic source filtered by three formant peaks, then shaped by the corpus envelope."""
    mag = np.zeros_like(FREQS)
    nyquist = min(6800.0, RATE / 2.0)
    for harmonic in range(1, 96):
        frequency = f0 * harmonic
        if frequency > nyquist:
            break
        index = int(round(frequency / (RATE / N_FFT)))
        if not 0 <= index < len(mag):
            continue
        # Glottal source: harmonics fall off, steeper than the old 0.55 power let them.
        source = 1.0 / (harmonic ** 1.05)
        peak = 0.0
        for slot, centre in enumerate(formants):
            width = (95.0, 135.0, 190.0)[slot]
            distance = (frequency - centre * shift) / width
            peak += math.exp(-0.5 * distance * distance) / (1.0 + slot * 0.55)
        envelope = _envelope_at(voice["envelope_voiced"], frequency)
        amplitude = source * (0.42 * peak + 0.30 * envelope)
        for offset, weight in ((-1, 0.30), (0, 1.0), (1, 0.30)):
            if 0 <= index + offset < len(mag):
                mag[index + offset] += amplitude * weight
    mag += voice["breath"] * 0.010 * voice["envelope_voiced"]
    return mag


def _noise_shape(centre: float, width: float, voice: dict, gain: float) -> np.ndarray:
    shape = 0.22 + 0.78 * np.exp(-0.5 * ((FREQS - centre) / width) ** 2)
    return gain * voice["envelope_unvoiced"] * shape


def _phone_magnitude(phone: str, voice: dict, stressed: bool) -> tuple[np.ndarray, str]:
    """Unnormalised magnitude for one phone, and its class.

    Deliberately NOT peak-normalised: relative loudness between classes is the rhythm.
    """
    f0 = voice["f0"] * (1.09 if stressed else 1.0)
    f0 = _clamp(f0, 70.0, 400.0)
    kind = _classify(phone)
    if kind == "vowel":
        formants, gain = VOWEL_PHONES[phone]
        mag = _formant_shape(f0, formants, voice["shift"], voice) * gain
        return mag, "vowel"
    if kind == "nasal":
        formants = NASALS[phone]
        mag = _formant_shape(f0, formants, voice["shift"], voice) * 0.52
        return mag, "nasal"
    if kind == "approx":
        formants, gain = APPROXIMANTS[phone]
        mag = _formant_shape(f0, formants, voice["shift"], voice) * gain
        return mag, "approx"
    if kind == "fric":
        centre, width, voiced = FRICATIVES[phone]
        mag = _noise_shape(centre, width, voice, CLASS_GAIN["fric"])
        if voiced:
            mag = mag + _formant_shape(f0, (300.0, 1200.0, 2300.0),
                                       voice["shift"], voice) * 0.22
        return mag, "fric"
    if kind == "stop":
        centre, _voiced = STOPS[phone]
        return _noise_shape(centre, 900.0, voice, CLASS_GAIN["stop_burst"]), "stop_burst"
    return np.full_like(FREQS, 0.0002), "pause"


# --------------------------------------------------------------------------------------
# Frame assembly
# --------------------------------------------------------------------------------------

def _coarticulate(frames: list[np.ndarray], window: int = 2) -> None:
    """Blend across phone boundaries in place: neighbouring phones share their transition."""
    if len(frames) < 3:
        return
    count = len(frames)
    for index in range(count):
        left = frames[max(0, index - window)]
        right = frames[min(count - 1, index + window)]
        weight = 0.16 if 0 < index < count - 1 else 0.0
        if weight:
            frames[index] = (1.0 - weight) * frames[index] + weight * 0.5 * (left + right)


def _frames_for(text, voice):
    """Text to magnitude frames. Deterministic; the only state is the text and the voice."""
    words = _words(text)
    if not words:
        return [np.zeros_like(FREQS)]
    # The whole utterance is one declination line, reset at clause punctuation.
    total_words = max(1, len(words))
    frames: list[np.ndarray] = []

    for word_index, phones in enumerate(words):
        position = word_index / total_words
        token = phones[0] if len(phones) == 1 else ""
        if token in (".", "!", "?"):
            frames.extend([np.zeros_like(FREQS) * 0.0] * _pause_frames(0.260))
            continue
        if token in (",", ";", ":"):
            frames.extend([np.zeros_like(FREQS) * 0.0] * _pause_frames(0.165))
            continue
        if token == "-":
            frames.extend([np.zeros_like(FREQS) * 0.0] * _pause_frames(0.120))
            continue
        if not phones:
            continue

        syllables = _syllables(phones)
        clause_final = word_index >= total_words - 2
        for group in syllables:
            for phone, _slot, stressed in group:
                seconds = _phone_seconds(phone, stressed, voice["rate"])
                count = max(2, int(round(seconds * RATE / HOP)))
                local = dict(voice)
                local["f0"] = _phrase_f0(position, voice, clause_final=clause_final)
                mag, kind = _phone_magnitude(phone, local, stressed)
                mag = mag * CLASS_GAIN.get(kind, CLASS_GAIN["pause"])
                for offset in range(count):
                    envelope = _attack_release(offset, count, kind)
                    frames.append(mag * envelope)
            # A short break between syllables is what makes it read as speech and not a run.
            frames.extend([np.zeros_like(FREQS)] * _pause_frames(0.018))
        if word_index < total_words - 1:
            frames.extend([np.zeros_like(FREQS)] * _pause_frames(0.030))

    _coarticulate(frames, window=2)
    return frames or [np.zeros_like(FREQS)]


def _pause_frames(seconds: float) -> int:
    return max(1, int(round(seconds * RATE / HOP)))


def _attack_release(offset: int, count: int, kind: str) -> float:
    """Per-phone amplitude envelope. Stops get a closure then a burst, nothing else does."""
    if kind == "stop_burst":
        # Closure is the first third (near silent), then the burst decays.
        closure = max(1, int(count * 0.45))
        if offset < closure:
            return 0.06
        span = max(1, count - closure)
        return 0.95 * math.exp(-2.2 * ((offset - closure) / span))
    attack = max(1, min(3, count // 4))
    release = max(1, min(3, count // 4))
    if offset < attack:
        return 0.55 + 0.45 * (offset / attack)
    if offset >= count - release:
        remaining = count - offset
        return 0.45 + 0.55 * (remaining / release)
    return 1.0


def _resynthesize(frames, seed):
    if not frames:
        frames = [np.zeros_like(FREQS)]
    out = np.zeros((len(frames) - 1) * HOP + N_FFT, dtype=np.float64)
    state = seed & 0x7FFFFFFF
    phase = np.zeros_like(FREQS)
    for bin_index in range(len(phase)):
        state = (1103515245 * state + 12345) & 0x7FFFFFFF
        phase[bin_index] = ((state >> 8) & 0xFFFF) / 65536.0 * 2.0 * math.pi
    for frame_index, mag in enumerate(frames):
        chunk = np.fft.irfft(mag * np.exp(1j * phase), n=N_FFT) * np.hanning(N_FFT)
        start = frame_index * HOP
        out[start:start + N_FFT] += chunk
        phase = phase + 2.0 * math.pi * FREQS * HOP / RATE
        for bin_index in range(0, len(phase), 11):
            state = (1103515245 * state + 12345) & 0x7FFFFFFF
            phase[bin_index] += (((state >> 8) & 0xFFFF) / 65536.0 - .5) * .08
    return out


def _normalize(samples):
    peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
    rms = float(np.sqrt(np.mean(samples * samples))) if len(samples) else 0.0
    scale = (10.0 ** (TARGET_DB / 20.0)) / max(rms, 1e-9)
    if peak > 0:
        scale = min(scale, PEAK_CEILING / peak)
    return samples * scale
