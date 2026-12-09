from __future__ import annotations

import pathlib
import sys
import threading

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import toast  # noqa: E402
import voice  # noqa: E402


class FakeVoice:
    def __init__(self) -> None:
        self.seen = []
        self.done = threading.Event()

    def speak(self, profile: str, text: str) -> dict:
        self.seen.append((profile, text))
        self.done.set()
        return {"engine": "spectrogram", "digest": "blake3:direct"}


class FakeArchive:
    def __init__(self) -> None:
        self.rows = []
        self.done = threading.Event()

    def add(self, kind: str, text: str, *, role: str = "", **extra) -> dict:
        row = {"kind": kind, "text": text, "role": role, **extra}
        self.rows.append(row)
        if kind == "call-opening":
            self.done.set()
        return row


class FakeDialin:
    def call_tone(self, row: dict, tone: str, *, number: str = "") -> dict:
        return {"played": False, "path": "tone.wav", "number": number, "dialled": ""}


class FakeCalls:
    def __init__(self) -> None:
        self.started = []

    def start_listening(self, call: str) -> None:
        self.started.append(call)


class FakeMic:
    def start(self) -> None:
        return None


def main() -> None:
    service = voice.VoiceService(play=False)
    try:
        receipt = service.speak("civilian", "The lane is clear.")
        assert receipt["engine"] == "spectrogram", receipt
        assert receipt["state"] == "produced", receipt
        assert receipt["digest"], receipt
        assert pathlib.Path(receipt["artifact"]).is_file(), receipt
        assert service.state()["queue"] == [], service.state()["queue"]

        long_text = ("The lane is clear and the family is listening. " * 10).strip()
        long_receipt = service.speak("civilian", long_text)
        assert long_receipt["engine"] == "spectrogram", long_receipt
        assert long_receipt["state"] == "produced", long_receipt

        phone = service.phone_payload("civilian", "Phone line.")
        assert phone["audio_path"], phone
        played = service.play_rendered("civilian", "Phone line.", phone)
        assert played["engine"] == "spectrogram", played
        assert played["state"] == "produced", played

        service.table["profiles"]["legacy-edge"] = {
            "label": "Legacy edge", "engine": "sapi", "min_gap_ms": 900,
        }
        try:
            service.queue("legacy-edge", "This must not enter the queue.")
        except voice.Refused as error:
            assert error.code == "voice-engine-legacy", error
        else:
            raise AssertionError("a legacy profile entered the commons queue")
        assert service.state()["queue"] == [], service.state()["queue"]

        try:
            service.speak("legacy-edge", "This must not render.")
        except voice.Refused as error:
            assert error.code == "voice-engine-legacy", error
        else:
            raise AssertionError("a legacy profile rendered directly")

        fake_voice = FakeVoice()
        fake_archive = FakeArchive()
        app = object.__new__(toast.Toast)
        app.voice = fake_voice
        app.archive = fake_archive
        app.dialin = FakeDialin()
        app.calls = FakeCalls()
        app.mic = FakeMic()
        app._lane = lambda *args, **kwargs: None
        toast.Toast.begin_call(app, {
            "id": "call-test", "agent": "Buffy", "agent_id": "cua-chat",
            "civilian": "Chiara", "number": "100",
            "opening": [{"name": "Buffy", "profile": "cua-chat", "line": "Hello."}],
        })
        assert fake_archive.done.wait(5), fake_archive.rows
        assert fake_voice.seen == [("cua-chat", "Hello.")], fake_voice.seen
        opening = next(row for row in fake_archive.rows if row["kind"] == "call-opening")
        assert opening["voice"] == "spectrogram", opening
        assert opening["digest"] == "blake3:direct", opening

        source = (ROOT / "toast.py").read_text(encoding="utf-8")
        assert "voice.say(" not in source
        print("dialin voice engine ok", receipt["profile"], receipt["engine"])
    finally:
        service.stop()


if __name__ == "__main__":
    main()
