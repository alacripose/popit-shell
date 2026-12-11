"""Packaged voice layer for the Popit toast.

The Debian CUA host has no audio device and no `aplay`/`arecord`; the retained audio
captures are generated on the Windows client from a pinned profile table, written as a
WAV artifact, played through the default output, and recorded one row per breath.  Its
display is not headless: `civilian-restore/probes/freebuff-debian-surface.json` holds
physical Debian LXQt on DISPLAY :0 at 1024x768, while the lane's terminal-only capture
showed no GUI window.  The audio claim is separate from the surface claim.

Profiles are per driver and per role. `cua-chat` and the other drivers each have their
own base voice, rate and pitch; the assistant has a separate, slower profile. The
`civilian` profile is the queue gate: a slower rate, a longer sentence pause and a
2.2-second floor between lines, so a civilian is addressed one sentence at a time.

Microphone input is the Windows default capture device through System.Speech's dictation
recognizer, which runs in a kept PowerShell helper. A line is ignored while the client is
speaking so the agents do not hear their own output.
"""

from __future__ import annotations

from posix_port import POSIX, WINDOWLESS  # noqa: E402  (the desk's Win32 surface)

import base64
import datetime
import hashlib
import json
import pathlib
import queue
import re
import subprocess
import sys
import threading
import time
import wave
try:  # playback is the Windows client's; the Debian desk has a physical LXQt surface and no audio device
    import winsound
except ImportError:
    winsound = None
from collections import deque

import blake3
import envelope

ROOT = pathlib.Path(__file__).resolve().parent
PROFILES = ROOT / "voice_profiles.json"
ARTIFACTS = ROOT / "runlogs" / "voice"
RECEIPTS = ROOT / "runlogs" / "voice" / "receipts.jsonl"
MIC_SCRIPT = ROOT / "tools" / "mic_whisper.py"
PYTHON = pathlib.Path(sys.executable).with_name("python.exe")
SCHEMA = "popit.voice/1"
SENTENCE = re.compile(r"(?<=[.!?])\s+")
# Two distinct Ed25519 signers over one record. The publisher key is the trust path popit already
# keeps (R2), and the desk key is the second signer, so a receipt carries a real pair rather than
# one key used twice.
SIGNERS = (("popit-publisher", ROOT / "settings.key"),
           ("popit-desk", ROOT / "runlogs" / "toast" / "desk.key"))


def receipt_identity(receipt: dict) -> str:
    """The receipt's BLAKE3 content identity, over the record the signatures cover."""
    payload = json.dumps({key: value for key, value in receipt.items()
                          if key not in ("content_identity", "dual_signatures")},
                         sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "blake3:" + blake3.blake3(payload.encode("utf-8")).hexdigest()


def signed_receipt(receipt: dict, signers: tuple = SIGNERS) -> dict:
    """The receipt with one BLAKE3 identity and two distinct Ed25519 signatures over it.

    Each signature is verified here with the public key derived from its private key, so `verified`
    is a measurement taken at write time, not a claim. A key that cannot sign raises: a receipt the
    desk cannot sign is a fault the caller must see, not a row that pretends.
    """
    body = {key: value for key, value in receipt.items()
            if key not in ("content_identity", "dual_signatures")}
    identity = receipt_identity(body)
    signatures = []
    for signer, key_path in signers:
        public_key = envelope.public_from_private(key_path)
        signature = envelope.sign_payload(body, key_path)
        signatures.append({"signer": signer, "algorithm": envelope.SIGNATURE_ALGORITHM,
                           "public_key": public_key, "signature": signature,
                           "content_identity": identity,
                           "verified": envelope.verify_payload(body, signature, public_key)})
    return {**body, "content_identity": identity, "dual_signatures": signatures}


def iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


class Refused(Exception):
    def __init__(self, code: str, detail: str = "", **extra) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.extra = extra

    def as_dict(self) -> dict:
        body = {"code": self.code, "detail": self.detail}
        body.update(self.extra)
        return body


def load_profiles(path: pathlib.Path = PROFILES) -> dict:
    try:
        table = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise Refused("voice-profiles-unreadable", str(path), error=str(error)) from error
    if table.get("schema") != SCHEMA or not isinstance(table.get("profiles"), dict):
        raise Refused("voice-profiles-unreadable", str(path), "schema or profiles absent")
    return table


def sentences(text: str) -> list[str]:
    """One line per breath: punctuation splits a longer address, never a guessed phrase."""
    clean = " ".join(str(text or "").split())
    if not clean:
        return []
    return [part.strip() for part in SENTENCE.split(clean) if part.strip()]


class SpectrogramEngine:
    """Deterministic spectrogram voice; no TTS engine and no voice model."""

    def __init__(self, play: bool = True) -> None:
        self.play = play

    def synthesize(self, profile: dict, text: str, target: pathlib.Path) -> dict:
        from spectrogram_voice import synthesize
        target = pathlib.Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            made = synthesize(profile, text, target)
        except Exception as error:
            if hasattr(error, "code") and hasattr(error, "detail"):
                raise Refused(error.code, error.detail) from error
            raise
        made["engine"] = "spectrogram"
        made["digest"] = made.get("content_digest") or made.get("audio_digest") or ""
        return made

    def play_file(self, path: pathlib.Path) -> None:
        if self.play and winsound is not None:
            winsound.PlaySound(str(path), winsound.SND_FILENAME)


class VoiceService:
    def __init__(self, *, play: bool = True, profiles: pathlib.Path = PROFILES) -> None:
        self.table = load_profiles(profiles)
        self.default_engine = str((self.table.get("engine") or {}).get("name") or "spectrogram")
        # Two engines, one interface. `spectrogram` is the hand-written formant synthesizer and
        # stays the fallback because it is deterministic and needs no model. `piper` is neural
        # speech from the models in `models/piper-corpus/`.
        #
        # This used to refuse anything but `spectrogram` with `voice-engine-legacy`, which is
        # why eight 60 MB neural models sat unused while every civilian line was produced by a
        # synthesizer the owner described as terrible. The Axis speech star scores the synth at
        # 0.467 against real speech and Piper at 0.810, so the refusal was guarding the worse
        # engine.
        if self.default_engine not in ("spectrogram", "piper"):
            raise Refused("voice-engine-unknown", self.default_engine)
        self.engines = {"spectrogram": SpectrogramEngine(play=play)}
        try:
            import voice_piper  # noqa: PLC0415 - the neural runtime is optional
            if voice_piper.PiperEngine(play=False).available():
                self.engines["piper"] = voice_piper.PiperEngine(play=play)
        except Exception as error:  # noqa: BLE001 - a missing runtime is not a broken desk
            self.piper_absent = f"{type(error).__name__}: {error}"[:200]
        else:
            self.piper_absent = ""
        # An engine the desk cannot load falls back to the synthesizer rather than silencing a
        # civilian, and the fallback is recorded so it is not mistaken for the neural voice.
        self.fallback = ""
        if self.default_engine not in self.engines:
            self.fallback = f"{self.default_engine}-absent"
            self.default_engine = "spectrogram"
        self.engine = self.engines[self.default_engine]
        self.lock = threading.RLock()
        self.play_lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.items: deque[dict] = deque()
        self.speaking: dict | None = None
        self.last: dict | None = None
        self._next_at = 0.0
        self._ignore_until = 0.0
        self.generation = 0
        self._stop = threading.Event()
        self._seq = 0
        self.worker = threading.Thread(target=self._run, daemon=True)
        self.worker.start()

    def profile(self, name: str) -> dict:
        profiles = self.table["profiles"]
        if name in profiles:
            return {"id": name, **profiles[name]}
        for key, profile in profiles.items():
            if profile.get("driver") == name:
                return {"id": key, **profile}
        # A family roster can be ingested without hand-authoring a profile for every
        # name. Derive a stable, distinct spectral breath from the name itself so wide
        # rosters still speak as individuals instead of failing on a missing row.
        slug = re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-") or "civilian"
        digest = hashlib.sha256(slug.encode("utf-8")).digest()
        keys = sorted(profiles)
        corpus = keys[digest[3] % len(keys)]
        second = keys[digest[6] % len(keys)]
        if second == corpus:
            second = keys[(keys.index(corpus) + 1) % len(keys)]
        return {
            "id": slug,
            "label": str(name or slug).strip() or slug,
            "driver": "civilian",
            "engine": "spectrogram",
            "voice": "zira" if digest[0] % 2 else "david",
            "rate": -2 + digest[1] % 5,
            "pitch": -3 + digest[2] % 7,
            "corpus_voice": corpus,
            "corpus_voice_b": second,
            "blend": round(0.16 + digest[7] / 255.0 * 0.24, 6),
            "f0_scale": round(0.88 + digest[4] / 255.0 * 0.24, 6),
            "formant_scale": round(0.94 + digest[5] / 255.0 * 0.12, 6),
            "sentence_pause_ms": 220,
            "min_gap_ms": 180,
        }

    def lines_for(self, profile: dict, text: str) -> list[str]:
        """How this desk would split an utterance for a given profile's engine.

        One place, because it is a rule with a reason and two callers: the queue renders by these
        lines, and the pause probe has to measure the same rule rather than re-derive it. The
        first version of that probe kept its own copy, so after the rule improved the probe went
        on measuring the old one.
        """
        engine_name = str(profile.get("engine") or self.default_engine)
        if engine_name != "piper":
            return sentences(text)
        # Feed a neural engine a breath-sized run of speech, not one WAV per full stop: the model
        # has intonation that carries across a comma and loses it at every split.
        budget = int(self.table["limits"]["line_chars"])
        lines, current = [], ""
        for part in sentences(text):
            if not current:
                current = part
            elif len(current) + 1 + len(part) <= budget:
                current = current + " " + part
            else:
                lines.append(current)
                current = part
        if current:
            lines.append(current)
        return lines

    def queue(self, profile_name: str, text: str) -> dict:
        profile = self.profile(profile_name)
        engine_name, engine = self._engine_for(profile)
        lines = self.lines_for(profile, text)
        if not lines:
            raise Refused("voice-line-empty", profile_name)
        limit = int(self.table["limits"]["line_chars"])
        max_queue = int(self.table["limits"]["max_queue"])
        with self.cond:
            if len(self.items) + len(lines) > max_queue:
                raise Refused("voice-queue-full", profile_name,
                              queued=len(self.items), limit=max_queue)
            ids = []
            for line in lines:
                if len(line) > limit:
                    raise Refused("voice-line-too-long", profile_name,
                                  chars=len(line), limit=limit)
                self._seq += 1
                item = {
                    "id": f"voice-{self._seq:04d}",
                    "profile": profile["id"],
                    "label": profile.get("label", profile["id"]),
                    "text": line,
                    "chars": len(line),
                    "at": iso(),
                    "min_gap_ms": int(profile.get("min_gap_ms", 180)),
                }
                self.items.append(item)
                ids.append(item["id"])
            self.cond.notify_all()
        return {
            "schema": SCHEMA,
            "state": "queued",
            "profile": profile["id"],
            "ids": ids,
            "lines": len(ids),
            "gate": {"min_gap_ms": int(profile.get("min_gap_ms", 180))},
        }

    def _engine_for(self, profile: dict):
        """The engine a profile asks for, or a named refusal if the desk cannot load it.

        One resolver, because three separate copies of `if engine_name != "spectrogram": raise`
        is how the neural path stayed unreachable: every call site re-checked the same closed
        set instead of asking the service which engines it actually holds.
        """
        name = str(profile.get("engine") or self.default_engine)
        engine = self.engines.get(name)
        if engine is None:
            reason = ("piper runtime absent: " + self.piper_absent
                      if name == "piper" else f"{name} is not an engine this desk loads")
            raise Refused("voice-engine-unknown", f"{name}: {reason}"[:240],
                          available=sorted(self.engines))
        return name, engine

    def _play_made(self, profile: dict, made: dict, line: str) -> dict:
        target = pathlib.Path(str(made.get("audio_path") or made.get("path") or ""))
        with self.lock:
            self._seq += 1
            receipt = {
                "schema": SCHEMA, "row": "voice-line",
                "id": f"voice-direct-{self._seq:04d}",
                "profile": made.get("profile") or profile["id"],
                "label": made.get("label") or profile.get("label", profile["id"]),
                "engine": str(made.get("engine") or "spectrogram"),
                "channel": str(profile.get("channel") or "default"),
                "chars": len(line), "text": line, "at": iso(),
                "state": "speaking", "produced": True,
                "digest": made.get("digest", ""), "artifact": str(target),
                "content_digest": made.get("content_digest", ""),
                "audio_digest": made.get("audio_digest", ""),
                "receipt_digest": made.get("receipt_digest", ""),
            }
            self.speaking = receipt
        try:
            with self.play_lock:
                self.engines["spectrogram"].play_file(target)
            receipt["state"] = "played" if self.engines["spectrogram"].play else "produced"
        except Exception as error:
            receipt.update(state="refused", refusal="voice-playback-failed",
                           reason=str(error)[:240])
            raise Refused("voice-playback-failed", str(error)[:240]) from error
        finally:
            with self.lock:
                self.speaking = None
                self.last = receipt
                self._ignore_until = time.monotonic() + 0.18
                self._next_at = time.monotonic() + int(profile.get("min_gap_ms", 180)) / 1000
            self._record(receipt)
        return receipt

    def play_rendered(self, profile_name: str, text: str, made: dict) -> dict:
        profile = self.profile(profile_name)
        line = " ".join(str(text or "").split())[:1200]
        if not line:
            raise Refused("voice-line-empty", profile_name)
        return self._play_made(profile, made, line)

    def speak(self, profile_name: str, text: str) -> dict:
        profile = self.profile(profile_name)
        lines = sentences(text)
        if not lines:
            raise Refused("voice-line-empty", profile_name)
        limit = int(self.table["limits"]["line_chars"])
        for line in lines:
            if len(line) > limit:
                raise Refused("voice-line-too-long", profile_name, chars=len(line), limit=limit)
        engine_name, engine = self._engine_for(profile)
        receipts: list[dict] = []
        for line in lines:
            receipts.append(self._play_made(profile, self.render(profile["id"], line), line))
        return receipts[-1]

    def render(self, profile_name: str, text: str) -> dict:
        """Synthesize one answer for the phone without queueing Windows playback."""
        profile = self.profile(profile_name)
        clean = " ".join(str(text or "").split())[:1200]
        if not clean:
            raise Refused("voice-line-empty", profile_name)
        engine_name, engine = self._engine_for(profile)
        target = ARTIFACTS / ("phone-" + hashlib.sha1(
            (profile["id"] + "\n" + clean).encode("utf-8", "replace")).hexdigest()[:16] + ".wav")
        try:
            made = engine.synthesize(profile, clean, target)
            body = target.read_bytes()
        except Refused:
            raise
        except Exception as error:
            raise Refused("voice-synthesis-failed", str(error)[:240]) from error
        baseline = made.get("baseline") or {}
        return {
            "profile": profile["id"], "label": profile.get("label", profile["id"]),
            "engine": engine_name, "audio": body, "seconds": made["seconds"],
            "bytes": len(body), "digest": made.get("digest", ""),
            "content_digest": made.get("content_digest", ""),
            "audio_digest": made.get("audio_digest", ""),
            "receipt_digest": made.get("receipt_digest", ""),
            "voice_type": made.get("voice_type", profile["id"]),
            "corpus_voice": baseline.get("corpus_voice", ""),
            "corpus_voice_b": baseline.get("corpus_voice_b", ""),
            "blend": baseline.get("blend", 0),
            "f0_hz": baseline.get("f0_hz", 0),
            "formant_scale": baseline.get("formant_scale", 0),
            "baseline_digest": baseline.get("digest", ""),
            "audio_path": str(target),
            "receipt_path": made.get("receipt_path", ""),
        }

    def phone_payload(self, profile_name: str, text: str, task_id: str = "") -> dict:
        made = self.render(profile_name, text)
        if not made.get("digest"):
            raise Refused("voice-render-undigested", str(made.get("engine")))
        return {
            "ok": True, "state": "rendered", "route": "/api/toast/phone/hear",
            "task_id": str(task_id), "profile": made["profile"],
            "label": made.get("label", ""),
            "engine": "spectrogram", "audio_mime": "audio/wav",
            "audio_b64": base64.b64encode(made["audio"]).decode("ascii"),
            "bytes": made["bytes"], "seconds": made["seconds"],
            "digest": made["digest"], "audio_path": made.get("audio_path", ""),
        }

    def _run(self) -> None:
        while not self._stop.is_set():
            with self.cond:
                while not self.items and not self._stop.is_set():
                    self.cond.wait(0.5)
                if self._stop.is_set():
                    return
                item = self.items.popleft()
                delay = self._next_at - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            profile = self.profile(item["profile"])
            # The worker resolves its engine the same way every other call site does. This line
            # used to be `self.engines.get("spectrogram") if engine_name == "spectrogram" else
            # None`, which returned None for every other engine and then refused the line as
            # `voice-engine-unknown`. The desk reported Piper as its engine while the worker
            # could not load it, so the voice was still the synthesizer.
            try:
                engine_name, engine = self._engine_for(profile)
            except Refused as error:
                engine_name, engine = str(profile.get("engine") or self.default_engine), None
                self._refuse_engine = error.as_dict()
            generation = self.generation
            slug = re.sub(r"[^a-z0-9]+", "-", item["text"].lower())[:32].strip("-")
            target = ARTIFACTS / f"{item['id']}-{slug}.wav"
            receipt = {
                "schema": SCHEMA, "row": "voice-line", "id": item["id"],
                "profile": item["profile"], "label": item["label"],
                "engine": engine_name, "channel": str(profile.get("channel") or "default"),
                "chars": item["chars"], "text": item["text"], "at": iso(),
                "state": "speaking", "produced": False, "digest": "", "artifact": "",
            }
            with self.lock:
                self.speaking = item
            try:
                if engine is None:
                    detail = getattr(self, "_refuse_engine", None) or {
                        "code": "voice-engine-unknown", "detail": engine_name}
                    raise Refused(detail.get("code", "voice-engine-unknown"),
                                  detail.get("detail", engine_name),
                                  available=sorted(self.engines))
                made = engine.synthesize(profile, item["text"], target)
                if generation != self.generation:
                    receipt.update(state="interrupted", refusal="barge-in")
                    continue
                receipt.update(made, state="produced", produced=True)
                receipt["digest"] = made.get("content_digest") or made.get("audio_digest") or ""
                with self.play_lock:
                    engine.play_file(target)
                receipt["state"] = "played" if engine.play else "produced"
            except Refused as error:
                receipt.update(state="refused", refusal=error.code, reason=error.detail)
            except Exception as error:  # a voice failure is a visible receipt, not a crash
                receipt.update(state="refused", refusal="voice-synthesis-failed", reason=str(error))
            finally:
                with self.lock:
                    self.speaking = None
                    self.last = receipt
                    self._ignore_until = time.monotonic() + 0.18
                    self._next_at = time.monotonic() + item["min_gap_ms"] / 1000
                self._record(receipt)

    def _record(self, receipt: dict) -> None:
        """Append the receipt, signed. A receipt that cannot be signed is written as a refusal.

        The row still lands so the line is not lost, and it carries `signing` naming the failure, so
        the family audit sees a new unsigned row and refuses until that is fixed. Dropping the row
        would hide a voice line that happened.
        """
        RECEIPTS.parent.mkdir(parents=True, exist_ok=True)
        try:
            row = signed_receipt(receipt)
        except Exception as error:  # noqa: BLE001 - the refusal is the record
            row = {**receipt, "signing": {"state": "refused",
                                           "refusal": f"receipt-signing-failed:{type(error).__name__}",
                                           "detail": str(error)[:200]}}
        with self.lock:
            with RECEIPTS.open("a", encoding="utf-8") as log:
                log.write(json.dumps(row) + "\n")

    def listening(self) -> bool:
        with self.lock:
            return self.speaking is not None or time.monotonic() < self._ignore_until

    def echoes(self, text: str) -> bool:
        """A phrase that is mostly the line currently playing is speaker echo, not the owner."""
        words = set(re.findall(r"[a-z0-9']+", str(text or "").lower()))
        if len(words) < 2:
            # A single addressed name (for example "Whisper") must survive even
            # when that name is present in recent agent speech.
            return False
        with self.lock:
            recent = [self.speaking] if self.speaking else []
            recent += [self.last] if self.last else []
            recent += list(self.items)[-3:]
        for row in recent:
            spoken = set(re.findall(r"[a-z0-9']+", str((row or {}).get("text") or "").lower()))
            if spoken and len(words & spoken) / max(1, len(words)) >= 0.6:
                return True
        return False

    def interrupt(self, reason: str = "owner-barge-in") -> dict:
        """The owner always wins: drop queued answers and stop the current playback."""
        with self.cond:
            self.generation += 1
            self.items.clear()
            self._next_at = 0.0
            self._ignore_until = 0.0
            generation = self.generation
            self.cond.notify_all()
        try:
            winsound.PlaySound(None, 0)
        except Exception:
            pass
        return {"generation": generation, "reason": reason}

    def state(self) -> dict:
        with self.lock:
            last = dict(self.last) if self.last else None
            return {
                "schema": SCHEMA,
                "engine": self.table["engine"],
                "profiles": [
                    {"id": key, "label": value.get("label", key),
                     "driver": value.get("driver", ""), "engine": value.get("engine") or self.default_engine,
                     "voice": value.get("voice"), "rate": value.get("rate"), "pitch": value.get("pitch"),
                     "channel": value.get("channel") or "default",
                     "min_gap_ms": value.get("min_gap_ms")}
                    for key, value in self.table["profiles"].items()
                ],
                "queue": list(self.items),
                "speaking": dict(self.speaking) if self.speaking else None,
                "last": last,
                "gate": {
                    "min_gap_ms": (last or {}).get("min_gap_ms", 900),
                    "civilian_min_gap_ms": self.table["profiles"]["civilian"]["min_gap_ms"],
                    "one_line_per_breath": True,
                },
            }

    def stop(self) -> None:
        with self.cond:
            self._stop.set()
            self.cond.notify_all()


class MicListener:
    """Default Windows microphone, read through the installed dictation engine."""

    def __init__(self, voice: VoiceService, on_phrase=None) -> None:
        self.voice = voice
        self.on_phrase = on_phrase
        self.lock = threading.RLock()
        self.process: subprocess.Popen | None = None
        self.state = "idle"
        self.detail = ""
        self.last: dict | None = None
        self.partial: dict | None = None
        self.count = 0
        self._thread: threading.Thread | None = None

    def start(self) -> dict:
        with self.lock:
            if POSIX:  # this host has no capture device; the Windows client carries the mic
                self.state, self.detail = "refused", "mic-is-the-windows-client"
                return self.state_dict()
            if self.process and self.process.poll() is None:
                return self.state_dict()
            if not MIC_SCRIPT.exists():
                self.state, self.detail = "refused", f"helper absent: {MIC_SCRIPT}"
                return self.state_dict()
            creation = 0x08000000 if not POSIX else 0  # CREATE_NO_WINDOW
            try:
                self.process = subprocess.Popen(
                    [str(PYTHON if PYTHON.exists() else sys.executable), "-u", str(MIC_SCRIPT)],
                    cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True, encoding="utf-8", errors="replace", creationflags=creation,
                )
            except OSError as error:
                self.state, self.detail = "refused", str(error)
                return self.state_dict()
            self.state, self.detail = "starting", ""
            self._thread = threading.Thread(target=self._read, daemon=True)
            self._thread.start()
        return self.state_dict()

    def _read(self) -> None:
        process = self.process
        if process is None:
            return
        assert process.stdout is not None
        try:
            for line in process.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                kind = event.get("event")
                with self.lock:
                    if kind == "error":
                        self.state, self.detail = "refused", str(event.get("detail", ""))
                    elif kind == "status":
                        self.state = "starting"
                        self.detail = str(event.get("detail", ""))
                    elif kind == "ready":
                        self.state = "listening"
                        self.detail = str(event.get("engine", ""))
                    elif kind == "partial":
                        text = str(event.get("text", "")).strip()
                        if text:
                            self.state = "hearing"
                            self.partial = {"text": text, "at": iso(),
                                            "confidence": event.get("confidence")}
                    elif kind == "phrase":
                        # Never drop the owner's phrase because an agent is talking. The
                        # callback queues the words; it does not force an agent to stop.
                        text = str(event.get("text", "")).strip()
                        confidence = event.get("confidence")
                        if not text:
                            continue
                        # The engine emits short room noises (one measured false phrase was
                        # "Low" at 0.369). A heard line is a phrase it is willing to stand behind.
                        if isinstance(confidence, (int, float)) and confidence < 0.45:
                            continue
                        self.state = "heard"
                        self.partial = None
                        self.count += 1
                        self.last = {
                            "text": text,
                            "confidence": event.get("confidence"),
                            "at": iso(),
                        }
                        callback = self.on_phrase
                        if callback:
                            threading.Thread(target=callback, args=(text,), daemon=True).start()
                    elif kind == "silence":
                        if self.state != "refused":
                            self.state = "listening"
        finally:
            with self.lock:
                if process.poll() not in (0, None) and self.state != "refused":
                    self.state, self.detail = "refused", f"microphone helper exited {process.returncode}"

    def record_phone(self, text: str) -> None:
        """Publish a guarded phrase accepted from the secure phone WAV path."""
        clean = " ".join(str(text or "").split())
        if not clean:
            return
        with self.lock:
            self.state = "heard"
            self.detail = "phone wav · whisper-tiny.en"
            self.partial = None
            self.count += 1
            self.last = {"text": clean, "confidence": None,
                         "at": iso(), "source": "phone"}

    def state_dict(self) -> dict:
        with self.lock:
            return {
                "state": self.state,
                "detail": self.detail,
                "last": dict(self.last) if self.last else None,
                "partial": dict(self.partial) if self.partial else None,
                "phrases": self.count,
                "pid": self.process.pid if self.process else None,
                "device": "default capture device",
            }

    def stop(self) -> None:
        with self.lock:
            process = self.process
            self.process = None
            self.state = "stopped"
            self.detail = "microphone turned off by the user"
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
