import threading
import time
import wave

import numpy as np
import pytest
from rich.console import Console

from zong import recorder

RATE = 8000


class FakeStream:
    """Stands in for the microphone: one second of playing, then silence."""

    def __init__(self, callback, **kwargs):
        self.callback, self.running = callback, True

    def _feed(self):
        block, t, start = RATE // 100, 0, time.monotonic()
        while self.running:
            level = 0.3 if t < RATE else 0.0
            self.callback(np.full((block, 1), level, np.float32), block, None, None)
            t += block
            time.sleep(max(0.0, start + t / RATE - time.monotonic()))  # real time, like a microphone

    def __enter__(self):
        threading.Thread(target=self._feed, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.running = False


def test_auto_stop_after_silence_writes_the_whole_take(tmp_path, monkeypatch):
    monkeypatch.setattr(recorder.sd, "InputStream", FakeStream)
    monkeypatch.setattr(recorder.sd, "query_devices", lambda device, kind: {"default_samplerate": RATE})
    dest = tmp_path / "take.wav"

    recorder.record(dest, Console(quiet=True), auto_stop=0.5)

    with wave.open(str(dest)) as wav:
        seconds = wav.getnframes() / wav.getframerate()
        first = np.frombuffer(wav.readframes(10), "<i2")
    assert 1.4 < seconds < 2.5
    assert first[0] == round(0.3 * 32767)


def test_a_microphone_that_goes_away_ends_the_take_and_keeps_what_came_before(tmp_path, monkeypatch):
    class Unplugged(FakeStream):
        def _feed(self):
            for _ in range(20):
                self.callback(np.full((RATE // 100, 1), 0.3, np.float32), RATE // 100, None, None)

    monkeypatch.setattr(recorder.sd, "InputStream", Unplugged)
    monkeypatch.setattr(recorder.sd, "query_devices", lambda device, kind: {"default_samplerate": RATE})
    monkeypatch.setattr(recorder, "LOST_AFTER", 0.3)
    dest = tmp_path / "take.wav"
    with pytest.raises(recorder.MicrophoneLost):
        recorder.capture(dest, None, 1, lambda: False, lambda seconds, db: None)
    with wave.open(str(dest)) as wav:
        assert wav.getnframes() == 20 * (RATE // 100)
