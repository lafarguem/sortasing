"""Singing along to a song's original, your pitch drawn as you sing (`zong serve`, the page's Sing
tab): the recording plays in your headphones, its singer's melody scrolls by, and what you sing is drawn over it,
a fifth of a second behind you. You can play your instrument along. Nothing is kept of it, unless you record yourself
while you sing: then what the microphone sends, or another one hears, is a take of that song, marked as sung along.

- The recording sets the time: the melody was read from it, so what's drawn and what plays go together, and still
  do once you turn the recording down to sing on your own.
- Your pitch is read by the tracker that rates takes (rmvpe.py), which follows a voice over an instrument. On 90 s
  of each of 8 takes, voice and guitar in one microphone, it showed 69% of the sung moments at the right note; a
  tuner's way of finding the pitch (YIN), 23%, and it took the guitar alone for a voice a third of the time.
- It needs a little of what comes after a moment to be sure of it: read as it's sung, 29% of the sung moments
  were right; 0.1 s later, 61%; 0.2 s later, 67%. So each moment is read 0.12 s after it.
- Half a second of sound is enough for it: 2 s did no better.
- Nothing is assumed of what you sing: the note to expect isn't used to find yours, as you may be far from it.
  What it's sure of (SURE) is drawn plainly, and what it's less sure of (down to 0.2), faintly. Read as Live
  reads them, 63% of the sung moments were drawn plainly at the right note, 2% at a wrong one, and 12% of the
  guitar alone was drawn as a voice; with the faint ones, 80%, 8% and 30%. Only showing the less sure moments
  that carry on a sure note did no better than showing them all.
- The melody heard in the recording wanders: its singer slides into notes and bends them, and the tracker misreads
  some. With a tab of the song (tab.py), the notes it writes are what's drawn and what you're set against instead.
  On one song, the singer's own pitch through a written note was within half a semitone of it for 73% of the 450
  notes it was heard on, and within a semitone and a half for 92%.
- The words shown are the ones heard in the recording (Whisper's), with what it mishears. With the song's lyrics
  as written (Genius's, genius.lyrics()), those are shown instead, each word at the time the same word was heard
  (written(), in core/src/lines.rs): the heard words say when, the written ones what. On 9 songs, 274 of Genius's 289 lines were timed
  so; the others had no word that was heard, nor any other word heard in their place (a "woah" Whisper leaves out,
  a backing voice's line). A tab from Songsterr writes the words under its notes: then a word is shown when its
  note comes, syllable by syllable, as that's where its block is. On 2 songs, a word's note started 0.15 and 0.3 s
  after the word was heard, typically, and within 0.25 s of that for 6 words in 10.
- The louder your voice against your instrument, the more is shown: 97% of the sung moments with the voice 10 dB
  over it, 52% with the voice up to 10 dB under. So the microphone goes near your mouth.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

from zong import audio, zong_core
from zong.library import Library, Note

CONTOUR_HOP = 0.02  # the original's melody is kept every 20 ms
SURE = 0.5  # how sure the tracker is of a voice, for it to be drawn plainly, not faintly


def contour(track) -> list[float | None]:
    """The voice's pitch through a recording (rating.Track), every CONTOUR_HOP: semitones from A440, None where
    nobody sings."""
    return unpacked(zong_core.contour(track.cents.tolist(), track.voiced.tolist()))


class Live:
    """Your pitch as you sing, from the microphone's sound as it comes: each hundredth of a second is read once,
    a little after it (core/src/live.rs)."""

    def __init__(self, rate: int, device: str | None = None):
        self.rate, self.device = rate, device
        self._live = zong_core.Live(rate)

    def feed(self, samples: np.ndarray) -> list[list]:
        """Takes in what was just heard; the moments now read: [seconds since the first sample, semitones from
        A440 (None: no voice), how sure (0-1)]."""
        from zong import rmvpe

        self._live.hear(samples.astype("<f4").tobytes())
        window = self._live.look()
        read = self._live.read(rmvpe.salience(window, self.device)) if window else []
        return [[moment.at, None if moment.pitch is None else round(moment.pitch, 2), round(moment.sure, 2)] for moment in read]


@dataclass
class Song:
    """A song ready to sing along to."""

    title: str
    lines: list[dict]  # {"text", "start", "end", "words": [[word, start, end]…]}, timed in the recording
    contour: list[float | None]  # see contour()
    octaves: int  # how many octaves above the recording's singer your voice usually sits (under: negative)
    band: Path  # the recording without its singer…
    voice: Path  # …and its singer alone, each an mp3
    notes: list[list[float]] | None = None  # the melody as a tab writes it: [start, end, semitones from A440]…


def packed(pitch: list[float | None]) -> bytes:
    """A pitch every CONTOUR_HOP, as zong_core takes it."""
    return np.array([np.nan if p is None else p for p in pitch], "<f4").tobytes()


def unpacked(pitch: bytes) -> list[float | None]:
    return [None if p != p else round(p, 2) for p in np.frombuffer(pitch, "<f4").tolist()]


def tab_words(words: list[list] | None) -> list[zong_core.TabWord]:
    """The words a tab writes under its notes, as kept (originals.keep_tab()), as zong_core takes them."""
    return [zong_core.TabWord(text=text, start=start, end=end,
                              syllables=[zong_core.TabSyllable(text=part, start=since) for part, since in parts])
            for text, start, end, parts in words or []]


def shown(lines: list[zong_core.SungLine]) -> list[dict]:
    """Lines as they're kept, and as the page shows them: {"text", "start", "end", "words": [[word, start, end]…]}, a word
    sung syllable by syllable ending with [[letters sung so far, since when]…]."""
    return [{"text": line.text, "start": line.start, "end": line.end,
             "words": [[word.text, word.start, word.end]
                       + ([[[part.letters, part.since] for part in word.syllables]] if word.syllables else []) for word in line.words]}
            for line in lines]


def sung_lines(lines: list[dict]) -> list[zong_core.SungLine]:
    """shown()'s way back."""
    return [zong_core.SungLine(text=line["text"], start=line["start"], end=line["end"], words=[
        zong_core.SungWord(text=word[0], start=word[1], end=word[2],
                           syllables=[zong_core.Syllable(letters=letters, since=since) for letters, since in (word[3] if len(word) > 3 else [])])
        for word in line["words"]]) for line in lines]


def lines(melody) -> list[dict]:
    """The lines of an original's melody (melody.Melody) with the times they and their words are sung at, as shown()."""
    return shown(zong_core.heard_lines(melody.heard()))


def from_tab(words: list[list]) -> list[dict]:
    """The same, of the words a tab writes under its notes, for a song with no lyrics as written."""
    return shown(zong_core.tab_lines(tab_words(words)))


def written(text: list[str], melody, words: list[list] | None = None) -> list[dict] | None:
    """The same, of a song's lyrics as written, line by line: each word at the time it was heard in the recording, or that of
    the note a tab writes it on (core/src/lines.rs). None if they aren't this recording's lyrics."""
    lines = zong_core.written_lines(text, melody.heard(), tab_words(words))
    return None if lines is None else shown(lines)


def octaves(contour: list[float | None], takes: list) -> int:
    """How many octaves to move the melody to bring it nearest where your voice sits in these takes (melody.Melody)."""
    return zong_core.octaves(packed(contour), [take.heard() for take in takes])


class Recording:
    """A take of `song` as it's sung along to, kept among those waiting to be filed."""

    def __init__(self, songs: Library, song: str, rate: int):
        self.started = datetime.now()
        self._raw = songs.raw_path(self.started)
        self._recording = self._raw.with_suffix(".recording")  # not waiting to be filed until it's finished
        songs.note(self._raw, Note(song, sung_along=True))  # first, so it's known even if this is cut short
        self._take = audio.Recording(self._recording, 1, rate)

    def write(self, samples: np.ndarray) -> None:
        self._take.write(samples)

    def finish(self) -> Path:
        self._take.close()
        return self._recording.rename(self._raw)


class Unheard(Exception):
    """Why a microphone can't be recorded with, as it's to be said."""


# Records a microphone, by its name, into a file until it's told to stop, telling how long it has and how loud it is
# (recorder.capture()). Raises an exception that says why if it can't.
Capture = Callable[[str, Path, Callable[[], bool], Callable[[float, float], None]], None]


class Elsewhere:
    """A Recording made with another microphone than the one your pitch is read from. Raises Unheard if nothing comes of it."""

    def __init__(self, songs: Library, song: str, microphone: str, capture: Capture):
        self.started = datetime.now()
        self._songs, self._raw = songs, songs.raw_path(self.started)
        self._recording = self._raw.with_suffix(".recording")
        songs.note(self._raw, Note(song, sung_along=True))
        self._stop, self._heard, self._why = threading.Event(), threading.Event(), ""
        self._thread = threading.Thread(target=self._run, args=(microphone, capture))
        self._thread.start()
        while self._thread.is_alive() and not self._heard.wait(0.02):  # a headset's may take seconds: the song waits for it
            pass
        if not self._heard.is_set():
            self.drop()
            raise Unheard(self._why or f"“{microphone}” isn't sending any sound")

    def _run(self, microphone: str, capture: Capture) -> None:
        try:
            capture(microphone, self._recording, self._stop.is_set, lambda seconds, db: self._heard.set())
        except Exception as e:
            self._why = str(e)

    def write(self, samples: np.ndarray) -> None:
        """What the page's microphone heard: it isn't the one recorded."""

    def finish(self) -> Path:
        self._stop.set()
        self._thread.join()
        return self._recording.rename(self._raw)

    def drop(self) -> None:
        self._stop.set()
        self._thread.join()
        self._recording.unlink(missing_ok=True)
        self._songs.forget(self._raw)


class Session:
    """Singing along from the phone: the songs it can pick, what its page needs of one (song(), audio()), and your
    pitch read from its microphone as it comes (start(), hear()). One at a time, the phone's latest. The pitch
    tracker runs on the CPU here, as filing a take uses the GPU (rmvpe.pitch()): 45 ms a reading on an M4.

    With `songs` and `recorded`, what's sung can be recorded too (record()): `recorded(raw, started)` is told of each
    take, once it's among those waiting to be filed. With `capture`, it can be with another microphone."""

    def __init__(self, prepare: Callable[[str], Song], titles: list[str] | Callable[[], list[str]], device: str | None = "cpu",
                 started: Callable[[str], None] | None = None, songs: Library | None = None,
                 recorded: Callable[[Path, datetime], None] | None = None, capture: Capture | None = None):
        self._titles = titles
        self._prepare, self._device, self._started = prepare, device, started
        self._live: Live | None = None
        self._title = ""
        self._songs, self._recorded, self._capture = songs, recorded, capture
        self._recording: Recording | Elsewhere | None = None
        self._lock = threading.Lock()

    @property
    def titles(self) -> list[str]:
        return self._titles() if callable(self._titles) else self._titles

    def song(self, title: str) -> dict:
        """What the page draws and shows. Raises ValueError if it isn't one of `titles`."""
        if title not in self.titles:
            raise ValueError(title)
        song = self._prepare(title)
        return {"title": song.title, "lines": song.lines, "octaves": song.octaves,
                "contour": {"hop": CONTOUR_HOP, "pitch": song.contour}, "notes": song.notes, "sure": SURE}

    def audio(self, title: str, part: str) -> bytes:
        """The recording without its singer ("band"), or its singer alone ("voice"), as an mp3."""
        if title not in self.titles or part not in ("band", "voice"):
            raise ValueError(title)
        song = self._prepare(title)
        return (song.band if part == "band" else song.voice).read_bytes()

    def start(self, title: str, rate: int) -> None:
        """Sound is about to come at `rate`, for this song. Returns once the pitch tracker is ready."""
        if title not in self.titles:
            raise ValueError(title)
        live = Live(rate, self._device)
        live.feed(np.full(rate, 1e-3, np.float32))  # loads the tracker
        self.stop()
        with self._lock:
            self._live, self._title = Live(rate, self._device), title
        if self._started:
            self._started(title)

    def hear(self, samples: np.ndarray) -> list[list] | None:
        """As Live.feed(); None if start() wasn't called."""
        with self._lock:
            if self._live is None:
                return None
            if self._recording:
                self._recording.write(samples)
            return self._live.feed(samples)

    def record(self, microphone: str | None = None) -> bool:
        """Keeps what's heard from now on, as a take, or what another `microphone` hears, by its name. False if it can't:
        nothing is being sung along to. Raises Unheard if that microphone can't be recorded with."""
        with self._lock:
            live, title = self._live, self._title
            if live is None or self._songs is None:
                return False
            if self._recording is None and not microphone:
                self._recording = Recording(self._songs, title, live.rate)
            if self._recording:
                return True
        if self._capture is None:
            raise Unheard("only the Mac app records with another microphone")
        elsewhere = Elsewhere(self._songs, title, microphone, self._capture)  # your pitch is still read while it opens
        with self._lock:
            if self._live is live and self._recording is None:
                self._recording = elsewhere
                return True
        elsewhere.drop()  # the song was left meanwhile
        return False

    @property
    def recording(self) -> bool:
        return self._recording is not None

    def finish(self) -> bool:
        """Ends the take being recorded. False if there's none."""
        with self._lock:
            recording, self._recording = self._recording, None
        if recording is None:
            return False
        raw = recording.finish()
        if self._recorded:
            self._recorded(raw, recording.started)
        return True

    def stop(self) -> None:
        self.finish()
        with self._lock:
            self._live = None
