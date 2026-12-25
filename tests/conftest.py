import contextlib
import random
import subprocess
from types import SimpleNamespace

import numpy as np
import pytest
from typer.testing import CliRunner

from zong import cli, config, genius, isolate, library, melody, rating, songsterr, transcribe, widgets, youtube
from zong.library import Library
from zong.lyrics import words
from zong.rating import Metrics


def hearing(window, note: float, sure: float) -> bytes:
    """What the pitch tracker answers (rmvpe.salience()) when it hears this note all along (semitones from A440), as sure as
    that: it's between two of the pitches it knows, 20 cents apart, and the core reads it from how likely each is."""
    at = (note * 100 + 1200 * np.log2(44) - 1997.3794084376191) / 20
    under, share = int(at), at - int(at)
    likely = np.zeros((window.moments, 360), "<f4")
    likely[:, under], likely[:, under + 1] = sure * min(1, (1 - share) / share), sure * min(1, share / (1 - share))
    return likely.tobytes()


@pytest.fixture(autouse=True)
def own_settings(tmp_path, monkeypatch):
    """Keep every test off your own config.toml and ZONG_* variables, so how you set up
    Zong (e.g. stricter ratings) can't change what the tests see."""
    monkeypatch.setattr(config, "PATH", tmp_path / "settings" / "config.toml")
    monkeypatch.setattr(config, "FORMER_LIBRARIES", (str(tmp_path / "former"), str(tmp_path / "first")))  # not this Mac's own
    for name in ("ZONG_DIR", "ZONG_DEVICE", "ZONG_LANGUAGE", "GENIUS_ACCESS_TOKEN"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def trashed(tmp_path_factory, monkeypatch):
    """Where what's deleted goes, rather than to this Mac's own Trash."""
    folder = tmp_path_factory.mktemp("trash")
    monkeypatch.setattr(library, "trash", lambda path: path.rename(folder / path.name))
    return folder


@pytest.fixture(autouse=True)
def genius_pages(monkeypatch):
    """Songs' pages on Genius, by id, so that looking a song up never goes online. A song that isn't there
    isn't linked to any other (see test_genius.linked)."""
    pages: dict[int, dict] = {}
    monkeypatch.setattr(genius, "song", lambda genius_id, token: pages.get(genius_id, {}))
    return pages

# Invented lyrics, so tests don't depend on real songs.
SONGS = {
    "Harbor Lights": "the lanterns swing above the harbor wall / we counted ships until the evening fall / "
                     "your coat was wet with salt and rain / and every bell was ringing out your name / "
                     "so sail me home across the silver bay / i kept the light on every single day",
    "Kitchen Floor": "coffee on the stove at half past three / you hum a tune that sounds a lot like me / "
                     "the radio is crackling in the hall / and nobody is waiting for the call / "
                     "dance with me barefoot on the kitchen floor / nobody needs to know what we came for",
    "Gravel Road": "gravel on the highway and the dust in my eyes / a thousand yellow lines under purple skies / "
                   "i left my brother standing at the door / he said you wont be coming back no more / "
                   "drive until the engine starts to cry / drive until the morning says goodbye",
    "Winter Town": "snow is falling slowly on the frozen town / i wear the sweater that you handed down / "
                   "the chimney smoke is drawing letters in the air / i read them all and wish that you were there / "
                   "winter hold me winter let me go / i am tired of the cold and the snow",
}


def mishear(text: str, error: float, rng: random.Random, keep: float = 1.0) -> list[str]:
    """Simulate a Whisper transcript of a sung take: verse sung twice, some words misheard, dropped or added."""
    vocab = sorted({w for t in SONGS.values() for w in words(t)}) + ["yeah", "baby", "gonna"]
    sung = (words(text) * 2)[: int(len(words(text)) * 2 * keep)]
    out = []
    for w in sung:
        r = rng.random()
        if r < error / 2:
            out.append(rng.choice(vocab))
        elif r < error * 0.75:
            continue
        elif r < error:
            out += [w, rng.choice(vocab)]
        else:
            out.append(w)
    return [" ".join(out[i:i + 8]) for i in range(0, len(out), 8)]


@pytest.fixture
def rng():
    return random.Random(7)


@pytest.fixture
def tone(tmp_path):
    """Two seconds of silence, five of a guitar-ish tone, two of silence."""
    path = tmp_path / "take.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=2",
                    "-f", "lavfi", "-i", "sine=frequency=196:sample_rate=44100:duration=5",
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=2",
                    "-filter_complex", "[0][1][2]concat=n=3:v=0:a=1", str(path)], check=True)
    return path


SR = 44100


def sung_notes(seconds: float, detune_cents: float, rng: random.Random) -> "np.ndarray":
    """A voice-like tone holding 0.6 s notes of a major scale, each off by ±detune_cents, with vibrato."""
    import numpy as np

    t = np.arange(int(seconds * SR)) / SR
    note = (t // 0.6).astype(int)
    midi = 57 + np.array([0, 2, 4, 5, 7, 9, 11, 12])[note % 8]
    off = np.array([rng.choice((-1, 1)) * detune_cents for _ in range(note.max() + 1)])[note]
    cents = (midi - 69) * 100 + off + 25 * np.sin(2 * np.pi * 5.5 * t)
    phase = 2 * np.pi * np.cumsum(440 * 2 ** (cents / 1200)) / SR
    return sum(np.sin(k * phase) / k for k in range(1, 12)).astype(np.float32) * 0.2


def spoken(seconds: float, rng: random.Random) -> "np.ndarray":
    """Talking, roughly: voiced syllables of 120-250 ms whose pitch keeps gliding, in bursts with pauses."""
    import numpy as np

    out, t = np.zeros(int(seconds * SR), np.float32), 0.0
    while t < seconds - 0.3:
        n = int(rng.uniform(0.12, 0.25) * SR)
        glide = np.linspace(0, rng.choice((-1, 1)) * rng.uniform(150, 400), n)  # intonation: never held
        phase = 2 * np.pi * np.cumsum(440 * 2 ** ((rng.uniform(-900, -500) + glide) / 1200)) / SR
        i = int(t * SR)
        out[i:i + n] += (sum(np.sin(k * phase) / k for k in range(1, 12)) * np.sin(np.pi * np.arange(n) / n)).astype(
            np.float32) * 0.2
        t += n / SR + (rng.uniform(0.3, 0.8) if rng.random() < 0.2 else rng.uniform(0.0, 0.05))
    return out


def strums(seconds: float, bpm: float, speed_up: float = 0.0) -> "np.ndarray":
    """Plucked chords on every eighth note; speed_up is the tempo change from start to end."""
    import numpy as np

    out = np.zeros(int(seconds * SR) + SR, np.float32)
    decay = np.arange(SR) / SR
    pluck = sum(np.sin(2 * np.pi * f * decay) * np.exp(-6 * decay) for f in (110, 165, 220, 277)).astype(np.float32)
    t = 0.2
    while t < seconds:
        i = int(t * SR)
        out[i:i + SR] += pluck
        t += 30 / (bpm * (1 + speed_up * t / seconds))
    return out[: int(seconds * SR)] * 0.1


def ring_out(seconds: float) -> "np.ndarray":
    """The last chord left ringing into room noise: how a take ends (filing keeps 1.5 s past the playing)."""
    import numpy as np

    t = np.arange(int(seconds * SR)) / SR
    chord = sum(np.sin(2 * np.pi * f * t) for f in (110, 165, 220, 277)) * np.exp(-1.2 * t) * 0.1
    return (chord + np.random.default_rng(0).normal(0, 1e-3, t.size)).astype(np.float32)


def held_chords(seconds: float, bpm: float, speed_up: float = 0.0) -> "np.ndarray":
    """An organ-like pad: a new chord each bar, fading in with no attack; speed_up as in strums()."""
    import numpy as np

    chords = [[57, 61, 64], [62, 66, 69], [52, 56, 59], [57, 60, 64]]
    out, t, k = np.zeros(int(seconds * SR), np.float32), 0.0, 0
    while t < seconds:
        bar = 240 / (bpm * (1 + speed_up * t / seconds))
        i, j = int(t * SR), min(int((t + bar) * SR), len(out))
        tt = np.arange(j - i) / SR
        fade = np.minimum(1, tt / 0.4) * np.minimum(1, (bar - tt) / 0.1)
        out[i:j] += fade * sum(np.sin(2 * np.pi * 440 * 2 ** ((m - 69) / 12) * tt) for m in chords[k % 4])
        t, k = t + bar, k + 1
    return out * 0.05


class Zong:
    """Zong, set up, with a Whisper that hears `heard`, ratings that come out as `metrics`, and a melody
    followed as `melody`. `checked` and `transcribed` count the recordings checked for singing, and the ones
    transcribed."""

    def __init__(self, library: Library):
        self.library, self.heard, self.metrics, self.melody = library, [], Metrics(10, 0.02), None
        self.checked, self.transcribed = [], []

    def __call__(self, *args: str, input: str = ""):
        return CliRunner().invoke(cli.app, list(args), input=input)


@pytest.fixture
def zong(tmp_path, monkeypatch):
    zong = Zong(Library(tmp_path / "lib"))
    config.save(config.Config(library=str(zong.library.root)))
    monkeypatch.setattr(cli.models, "missing", lambda: [])
    monkeypatch.setattr(cli.models, "ready", lambda model: None)
    monkeypatch.setattr(cli.models, "is_ready", lambda model: True)
    hum = (0.1 * np.sin(2 * np.pi * 220 * np.arange(8000) / 8000)).astype(np.float32)  # a second of each stem
    monkeypatch.setattr(isolate, "separate", lambda src, start=0.0, seconds=None, progress=lambda share: None: progress(0.5) or SimpleNamespace(
        vocals_16k=lambda seconds=None: np.zeros(1, np.float32), vocals=hum, accompaniment=hum / 2, rate=8000))
    monkeypatch.setattr(transcribe, "transcribe", lambda samples, language=None, progress=None: zong.transcribed.append(1) or [
        transcribe.Line(line, []) for line in zong.heard])
    monkeypatch.setattr(rating, "pitch_track", lambda stems: rating.Track(  # an A3 held for a second, then silence
        np.full(200, 220.0), np.repeat([0.9, 0.1], 100), 0.0, 0.01))
    monkeypatch.setattr(rating, "analyze", lambda stems, track=None: zong.metrics)
    monkeypatch.setattr(melody, "extract", lambda stems, lines, track: zong.melody)
    monkeypatch.setattr(youtube, "available", lambda: False)  # whether or not yt-dlp is installed here
    zong.lyrics = {}  # what Genius has written of each song, by its id there: {id: (its page, the lines)}

    def lyrics(genius_id):
        if genius_id not in zong.lyrics:
            raise genius.GeniusError("Couldn't reach Genius (offline)")
        return zong.lyrics[genius_id]

    monkeypatch.setattr(genius, "lyrics", lyrics)

    def unreachable(*asked, **how):
        raise songsterr.TabError("Songsterr couldn't be reached (offline)")

    monkeypatch.setattr(songsterr, "_ask", unreachable)  # its API; a test says what it answers

    def sings(samples):  # hears singing in a low tone: 1 s of 16 kHz samples makes bin n n Hz
        zong.checked.append(1)
        return np.argmax(np.abs(np.fft.rfft(samples[:16_000]))) < 300

    monkeypatch.setattr(rating, "sings", sings)
    return zong


def recording(folder, name, seconds=25, hz=196, when=None):
    """A sound file standing in for a recording. The fake singing check (see `zong`) hears singing in a
    low tone like the default, not a high one."""
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    date = ["-metadata", f"creation_time={when}"] if when else []
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency={hz}:duration={seconds}", *date,
                    str(path)], check=True)
    return path


def add_take(library, src, song, start, end, recorded, lines, **tags):
    """File the part of `src` from `start` to `end` (seconds) as a take, as `zong add` does."""
    return library.add_take(library.encode(src, start, end), song, recorded, lines, **tags)


@pytest.fixture
def arrow_keys(monkeypatch):
    """Makes the pickers show up, as in a terminal: arrow_keys("down", "enter") answers them with those keys."""
    def press(*keys):
        presses = iter(keys)
        monkeypatch.setattr(cli, "_interactive", lambda: True)
        monkeypatch.setattr(widgets.terminal, "keys", lambda: contextlib.nullcontext(lambda: next(presses)))
    return press
