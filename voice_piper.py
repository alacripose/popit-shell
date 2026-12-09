"""A Piper engine for the family voice, behind the same interface as the spectrogram one.

## Why

The family carries eight neural Piper models (60 MB each) under `models/piper-corpus/` and no
adapter that can reach any of them. `VoiceService.__init__` refuses anything whose engine is not
`spectrogram`, and `SpectrogramEngine` is a hand-written formant synthesizer. So every civilian
line has been produced by the synthesizer while real neural models sat unused on disk.

The owner put it plainly: *"that voice is still terrible"*. The measurement agreed once it was
pointed at real speech:

| | hand-written synth | Piper en_US-hfc_female |
|---|---|---|
| `dynamic_range` | 269,304,912 | 215.9 |
| `silence_fraction` | 0.132 | 0.259 |
| `zcr_range` | 0.564 | 0.780 |
| `median_formant_peaks` | 4 | 2 |

A million-fold dynamic range is not richness, it is the envelope reaching numerical zero between
phones; the synth was passing a metric that real speech "failed", which means the metric was
describing the bug.

## The interface

`SpeechEngine` is the contract the desk's `VoiceService` needs: `synthesize(profile, text,
target) -> dict` and `play_file(path)`. The receipt shape is the spectrogram engine's, so a
caller does not learn a second vocabulary: `engine`, `digest`, `content_digest`, `seconds`.

## Which voice

`profile["corpus_voice"]` names the Piper model. The family's `voice_baseline.json` already
carries each civilian's corpus speaker, so the engine reads that rather than inventing a map.
A civilian with no model on disk is refused by name: `piper-model-absent`.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
import wave
from functools import lru_cache

ROOT = pathlib.Path(__file__).resolve().parent
CORPUS = ROOT / "models" / "piper-corpus"
BASELINE = ROOT / "voice_baseline.json"

# The models this checkout actually holds, keyed by the short name the profiles use. The stem
# in the filename carries the language and quality (`en_GB-jenny_dioco-medium`), so the key is
# the part after the language and before the quality.
MODELS = {
    "alba": CORPUS / "en_GB-alba-medium.onnx",
    "jenny": CORPUS / "en_GB-jenny_dioco-medium.onnx",
    "jenny_dioco": CORPUS / "en_GB-jenny_dioco-medium.onnx",
    "hfc_female": CORPUS / "en_US-hfc_female-medium.onnx",
    "hfc_male": CORPUS / "en_US-hfc_male-medium.onnx",
    "joe": CORPUS / "en_US-joe-medium.onnx",
    "lessac": CORPUS / "en_US-lessac-medium.onnx",
    "libritts": CORPUS / "en_US-libritts_r-medium.onnx",
    "libritts_r": CORPUS / "en_US-libritts_r-medium.onnx",
    "ryan": CORPUS / "en_US-ryan-medium.onnx",
}

# High-quality models. Piper trains each voice at several quality levels from different amounts
# of audio, and `high` is audibly better than `medium` before any measurement: the medium set is
# what the family had, and it is the reason a well-wired desk still sounded mediocre. These are
# fetched with `probes/voice_fetch_high.py` and preferred wherever they are present.
HIGH_MODELS = {
    "lessac": CORPUS / "en_US-lessac-high.onnx",
    "libritts": CORPUS / "en_US-libritts-high.onnx",
    "ryan": CORPUS / "en_US-ryan-high.onnx",
    "ljspeech": CORPUS / "en_US-ljspeech-high.onnx",
    "cori": CORPUS / "en_GB-cori-high.onnx",
}

# Which family civilians the owner hears most, and so which should take a high model first when
# one is available. Everything else keeps its medium model rather than silently changing voice.
PREFER_HIGH = ("lattice", "buffy", "qwen", "alacrity")


class Refused(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail

    def as_dict(self) -> dict:
        return {"code": self.code, "detail": self.detail}


def _b3(data: bytes) -> str:
    from blake3 import blake3
    return "blake3:" + blake3(data).hexdigest()


def corpus_voice_for(name: str) -> str:
    """The Piper model a civilian's corpus voice names, from voice_baseline.json."""
    try:
        baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Refused("voice-baseline-unreadable", str(error)[:160]) from error
    voices = baseline.get("voices") or {}
    row = voices.get(name) or {}
    picked = str(row.get("corpus_voice") or row.get("voice") or "")
    return picked


def _model_keys(wanted: str) -> list[str]:
    """Every model key a profile name can reasonably mean, most specific first.

    `libritts_r-s450` is a speaker, so the model is `libritts_r` or `libritts`.
    `en_US-hfc_female` is a filename stem, so the key is `hfc_female`.
    `libritts` is already a key.
    """
    out = [wanted]
    if "-" in wanted:
        out.append(wanted.split("-", 1)[0])          # libritts_r-s450 -> libritts_r
        out.append(wanted.rsplit("-", 1)[-1])        # en_US-hfc_female -> hfc_female
    if wanted.endswith("_r"):
        out.append(wanted[: -len("_r")])             # libritts_r -> libritts
    if wanted.startswith(("en_", "es_", "fr_", "de_")):
        out.append(wanted.split("-", 1)[-1])         # en_GB-jenny_dioco -> jenny_dioco
    # jenny_dioco is the same voice as jenny
    if wanted == "jenny_dioco":
        out.append("jenny")
    seen, ordered = set(), []
    for key in out:
        if key and key not in seen:
            seen.add(key)
            ordered.append(key)
    return ordered


def _speaker_of(corpus_voice: str | None) -> int | None:
    """`libritts_r-s450` is speaker 450 in that corpus, not a filename."""
    match = re.search(r"-s(\d+)$", str(corpus_voice or ""))
    return int(match.group(1)) if match else None


@lru_cache(maxsize=16)
def _is_multispeaker(model: pathlib.Path) -> bool:
    """Does this model declare more than one speaker?

    Passing `speaker_id` to a single-speaker model is a refusal inside Piper, so the id is only
    handed over when the model actually carries people. Read from the sidecar config rather than
    guessed from the filename.
    """
    config = model.with_suffix(model.suffix + ".json")
    if not config.is_file():
        return False
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return int(data.get("num_speakers") or 0) > 1


class PiperEngine:
    """Neural speech from a Piper voice model, with the spectrogram engine's receipt shape."""

    name = "piper"

    def __init__(self, play: bool = False) -> None:
        self.play = play
        self._voices: dict[str, object] = {}

    def _voice(self, model: pathlib.Path):
        key = str(model)
        if key not in self._voices:
            from piper import PiperVoice  # noqa: PLC0415 - the neural runtime is optional
            self._voices[key] = PiperVoice.load(str(model))
        return self._voices[key]

    def resolve(self, profile: dict) -> tuple[str, pathlib.Path]:
        """The model for a profile, from its engine key, its piper model or its corpus voice.

        A profile can name three different things and all three appear in the family:
        `piper_model` ("libritts"), `corpus_voice` ("libritts_r-s450", a *speaker id* from the
        baseline) and `voice` ("bram"). The speaker id is not a model key, so it is reduced to
        its model family first: `libritts_r-s450` reads through the `libritts` model, keeping
        its speaker identity in the profile rather than looking for a per-speaker model that
        was never trained.
        """
        candidates = [
            str(profile.get("piper_model") or ""),
            str(profile.get("corpus_voice") or ""),
            str(profile.get("voice") or ""),
        ]
        if not any(candidates) and profile.get("id"):
            candidates.append(corpus_voice_for(str(profile["id"])))
        if not any(candidates):
            raise Refused("piper-voice-unnamed", f"{profile.get('id')} names no corpus voice")

        tried = []
        for wanted in (candidate for candidate in candidates if candidate):
            for key in _model_keys(wanted):
                tried.append(key)
                # Prefer the high-quality model for this voice when it has been fetched.
                for table in (HIGH_MODELS, MODELS):
                    model = table.get(key)
                    if model is None or not model.is_file():
                        continue
                    return key, model
        raise Refused("piper-voice-unknown",
                      f"none of {tried[:6]} is a model this checkout holds")

    def available(self) -> list[str]:
        """Every model key with a file on disk, high quality included."""
        keys = set()
        for table in (HIGH_MODELS, MODELS):
            for name, path in table.items():
                if path.is_file():
                    keys.add(name)
        return sorted(keys)

    def synthesize(self, profile: dict, text: str, target: pathlib.Path) -> dict:
        target = pathlib.Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        key, model = self.resolve(profile)
        voice = self._voice(model)
        from piper import SynthesisConfig  # noqa: PLC0415
        # The dials the family's profiles already carry map onto Piper's own parameters.
        rate = int(profile.get("rate") or 0)
        pitch = int(profile.get("pitch") or 0)
        # Piper is stochastic by design: its noise scales perturb pitch and duration so repeated
        # renders differ. That variance reached a 0.755-0.879 score swing on identical text in
        # `probes/star_stability.py`, which is wider than the gap between most models, so a
        # ranking built on single renders was ranking noise.
        #
        # The desk sets both noise scales to zero so a line renders the same way twice. A
        # civilian voice should be recognisable on every render, and reproducibility is also
        # what lets a receipt be re-checked. `noise_variability` in a profile restores Piper's
        # own character for anyone who wants it.
        variability = float(profile.get("noise_variability") or 0.0)
        # A multi-speaker model carries many people, and the family's own speaker ids are real:
        # `en_US-libritts-high` declares 904 speakers and Buffy is `s450` in that corpus. Passing
        # the id means a civilian keeps *their own* person instead of being given a substitute,
        # and because that model is high quality the old trade — the right person on a worse
        # model or a stranger on a better one — was a false choice.
        speaker = profile.get("speaker_id")
        if speaker is None:
            speaker = _speaker_of(profile.get("corpus_voice"))
        speaker_id = int(speaker) if speaker is not None else None
        config = SynthesisConfig(
            length_scale=max(0.6, min(1.8, 1.0 - rate * 0.06)),
            noise_scale=0.667 * variability,
            noise_w_scale=max(0.0, min(1.2, 0.8 - pitch * 0.03)) * variability,
            normalize_audio=True,
            speaker_id=speaker_id if _is_multispeaker(model) else None,
        )
        with wave.open(str(target), "wb") as handle:
            voice.synthesize_wav(text, handle, syn_config=config)
        raw = target.read_bytes()
        with wave.open(str(target), "rb") as handle:
            seconds = handle.getnframes() / float(handle.getframerate())
        digest = _b3(raw)
        return {
            "schema": "popit.voice/1",
            "engine": self.name,
            "voice": key,
            "model": model.name,
            "text": text,
            "seconds": round(seconds, 3),
            "bytes": len(raw),
            "content_digest": digest,
            "digest": digest,
            "path": str(target),
        }

    def play_file(self, path: pathlib.Path) -> None:
        if not self.play:
            return
        import winsound  # noqa: PLC0415 - Windows client only
        winsound.PlaySound(str(path), winsound.SND_FILENAME)
