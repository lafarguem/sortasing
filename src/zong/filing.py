"""Filing takes: listening to one (voice separated, lyrics transcribed, rated), recognizing its song, and saving it.
A take whose song isn't clear is for the caller to ask about: song_options() gives the likeliest answers."""

import fcntl
import json
import queue
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import IO

import numpy as np

from zong import audio, config, feedback, genius, library as lib, melody, models, phone, rating, zong_core
from zong.feedback import Rated
from zong.library import Library
from zong.listener import Listener

MIN_TAKE_SECONDS = 20
AUDIO_SUFFIXES = frozenset({".aac", ".aif", ".aifc", ".aiff", ".caf", ".flac", ".m4a", ".mp3", ".ogg", ".opus", ".wav"})


@dataclass
class Choice:
    song: str | None  # None means Unsorted
    genius_id: int | None = None
    artist: str | None = None


@dataclass
class Heard:
    """A take that's been listened to (voice separated, lyrics transcribed, rated), not yet filed."""
    src: Path  # the recording
    take: Path  # its playing part, encoded as it will be filed: what was listened to
    recorded: datetime
    lines: list[str]
    metrics: rating.Metrics | None
    melody: melody.Melody | None


@dataclass
class Filed:
    """A take just filed, and how it rated."""
    path: Path
    root: Path  # the library it's in
    song: str | None  # None: Unsorted
    number: int | None  # among the song's takes, oldest first
    count: int | None
    rated: Rated | None  # None if it wasn't rated (filed without separating the voice)
    earlier: list[Rated]  # the song's other takes rated the same way
    original: lib.Original | None  # None too when the one it has is out of date
    has_original: bool


# What to file

def recordings(paths: list[Path], songs: Library) -> list[tuple[Path, datetime, str]]:
    """What to add, oldest first so each take filed can help recognize the later ones: the files named
    ("named"), and the audio files in the folders named ("folder"). Hidden files, like a recorder app's
    recently deleted recordings, and your library itself are left out."""
    found: dict[Path, str] = {}
    library = songs.root.resolve()
    for path in paths:
        if not path.is_dir():
            found[path.resolve()] = "named"  # always filed, even if it's in a folder named too
            continue
        for file in sorted(path.rglob("*")):
            if (file.suffix.lower() in AUDIO_SUFFIXES and file.is_file()
                    and not any(part.startswith(".") for part in file.relative_to(path).parts)
                    and not file.resolve().is_relative_to(library)):
                found.setdefault(file.resolve(), "folder")
    return sorted(((path, audio.recorded_at(path), kind) for path, kind in found.items()),
                  key=lambda recording: recording[1])


def waiting(songs: Library) -> list[tuple[Path, datetime, str]]:
    """The takes recorded but not filed yet, oldest first, as recordings() gives them."""
    return sorted(((path.resolve(), raw_time(path), "waiting") for path in songs.waiting()), key=lambda r: r[1])


def raw_time(path: Path) -> datetime:
    """When a raw recording waiting to be filed was made: its name says (see Library.raw_path)."""
    try:
        return datetime.strptime(path.name[:19], lib.RAW_STAMP)  # before any _2, or .m4a
    except ValueError:
        return audio.recorded_at(path)


def format_chosen(raw: Path) -> str | None:
    """The format a take waiting to be filed was recorded to be saved in (`zong rec --m4a`), if any."""
    chosen = raw.suffixes[-2][1:] if len(raw.suffixes) > 1 else None
    return chosen if chosen in lib.FORMATS else None


def why_not_a_song(path: Path, listener: Listener) -> str | None:
    """Why a recording found in a folder isn't worth filing, or None if it is. It takes a few seconds and
    comes first, so nothing that isn't a song gets transcribed, let alone looked up on Genius."""
    with listener.step("Checking for singing…"):
        samples = audio.load(path)
        start, end = audio.playing_bounds(samples)
        if end <= start:
            return "silent"
        if end - start < MIN_TAKE_SECONDS:
            return f"shorter than {MIN_TAKE_SECONDS} s"
        if not rating.sings(samples[int(start * audio.SAMPLE_RATE): int(end * audio.SAMPLE_RATE)]):
            return "no singing"
    return None


def silent(samples: np.ndarray) -> bool:
    """Whether a recording holds nothing at all, as when the microphone isn't allowed."""
    return samples.size == 0 or abs(samples).max() < 1e-4


def playing_seconds(samples: np.ndarray, start: float, end: float) -> float:
    """How long a take plays, given its audio.playing_bounds(): all of it when they found nothing."""
    return end - start if end > start else len(samples) / audio.SAMPLE_RATE


# Filing it

def listen(src: Path, recorded: datetime, songs: Library, language: str | None, isolate_voice: bool,
           listener: Listener, take_format: str | None = None,
           keep: Callable[[np.ndarray, float, float], bool] | None = None,
           go_on: Callable[[], None] = lambda: None, progress: Callable[[float], None] = lambda share: None) -> Heard | None:
    """Encode the take as it will be filed (as the library saves takes, or in `take_format`), then separate
    its voice, transcribe the lyrics and rate it. None if `keep`, given its samples and when the playing starts
    and ends, says it isn't worth keeping. `go_on` is called between steps: it raises to stop there.
    `progress` is told how much is done, from 0 to 1, from another thread."""
    from zong import isolate, transcribe
    from zong.hearing import Hearing

    with listener.step("Listening to the take…"):
        samples = audio.load(src)
        start, end = audio.playing_bounds(samples)
    if keep and not keep(samples, start, end):
        return None
    if end <= start:
        start, end = 0.0, len(samples) / audio.SAMPLE_RATE

    # What's analyzed is the take as filed, not the recording, so that analyzing it again (after an update,
    # say) reads the same: an mp3 isn't exactly what it was made from, and Whisper can hear the difference.
    take = songs.encode(src, start, end, take_format)
    try:
        metrics = sung = None
        go_on()
        with models.using:
            hearing = Hearing(end - start, progress, separated=isolate_voice)
            if isolate_voice:
                with listener.step("Separating your voice from the instrument…"):
                    hearing.open()
                    with hearing.step(hearing.separating) as part:
                        stems = isolate.separate(take, progress=part)
                voice = stems.vocals_16k()
            else:
                hearing.open()
                voice = audio.load(take)
            go_on()
            with listener.step("Transcribing the lyrics…"), hearing.step(hearing.hearing) as part:
                lines = transcribe.transcribe(voice, language, part)
            go_on()
            if isolate_voice:
                with listener.step("Rating the take…"), hearing.step(hearing.measuring):
                    track = rating.pitch_track(stems)
                    metrics = rating.analyze(stems, track)
                    sung = melody.extract(stems, lines, track)  # kept, for when the song has the original's melody
    except BaseException:
        take.unlink()
        raise
    return Heard(src, take, recorded, [line.text for line in lines], metrics, sung)


def heard_there(src: Path, recorded: datetime, heard: dict, songs: Library, take_format: str | None = None) -> Heard:
    """The same as listen(), for a take the phone app listened to: {"start", "end" (of the playing, in seconds), "metrics",
    "melody"}, as it measures them the same way."""
    sung = melody.Melody.from_json(json.dumps(heard["melody"]))
    metrics = rating.Metrics.from_json(json.dumps(heard["metrics"]))
    if sung is None or metrics is None:
        raise ValueError("it was sorted by another version of the app")
    return Heard(src, songs.encode(src, float(heard["start"]), float(heard["end"]), take_format), recorded, sung.lines, metrics, sung)


def recognize(lines: list[str], songs: Library, genius_token: str | None, listener: Listener,
              candidates: list[genius.Candidate] | None = None,
              ) -> tuple[Choice | None, list[tuple[str, float]], list[genius.Candidate]]:
    """The song, when your earlier takes or Genius make it clear. Never asks: with None comes what asking
    needs, your songs ranked by shared lyrics and Genius's guesses. Genius is only searched when
    `candidates` (from an earlier search) aren't given."""
    listener.heard(lines)
    ranked = songs.match(lines)
    if lib.is_confident(lines, ranked):
        listener.recognized(ranked[0][0], None)
        return Choice(ranked[0][0]), ranked, []

    if candidates is None:
        candidates = _search_genius(lines, genius_token, listener)
    if genius.is_confident(candidates):
        top = candidates[0]
        listener.recognized(top.title, top.artist)
        return _choice_for(top, songs), ranked, candidates
    return None, ranked, candidates


def _search_genius(lines: list[str], token: str | None, listener: Listener) -> list[genius.Candidate]:
    if not token:
        listener.no_genius_token()
        return []
    if not genius.snippets(lines):
        return []
    try:
        with listener.step("Looking up the lyrics on Genius…"):
            return genius.identify(lines, token)
    except genius.GeniusError as e:
        listener.genius_failed(str(e))
        return []


def _choice_for(candidate: genius.Candidate, songs: Library) -> Choice:
    """File under your existing folder for this song if there is one, even if you named it differently."""
    song = (songs.song_for_genius_id(candidate.genius_id) or songs.find_song(candidate.title)
            or lib.folder_name(candidate.title))
    if lib.is_unsorted(song):  # a song that's really called that
        song = lib.folder_name(f"{candidate.title} ({candidate.artist})")
    return Choice(song, candidate.genius_id, candidate.artist)


def song_options(ranked: list[tuple[str, float]], suggestion: genius.Candidate | None, songs: Library,
                 ) -> list[tuple[Choice, str, str]]:
    """The songs a take may be, as (choice, name, where it's from): Genius's guess, then your songs sharing its
    lyrics."""
    options = []
    if suggestion:
        options.append((_choice_for(suggestion, songs), f"{suggestion.title} — {suggestion.artist}", "Genius"))
    limits = zong_core.limits()
    for song, score in ranked[:limits.suggested]:
        if score > limits.suggested_score and all(choice.song != song for choice, _, _ in options):
            options.append((Choice(song), song, "your songs"))
    return options


def choice_named(name: str, songs: Library) -> Choice:
    """The song you typed: one of yours however it's typed, a new one, or Unsorted if you typed that, or nothing."""
    if lib.is_unsorted(name):
        return Choice(None)
    return Choice(songs.find_song(name) or lib.folder_name(name) or None)


def save(heard: Heard, choice: Choice, songs: Library, listener: Listener, source: str | None = None,
         note: lib.Note = lib.Note()) -> Filed:
    original = feedback.original_of(songs, choice.song, listener) if choice.song else None
    earlier = songs.takes_of(choice.song, melody=original is not None) if choice.song else []
    dest = songs.add_take(heard.take, choice.song, heard.recorded, heard.lines, choice.genius_id, choice.artist,
                          heard.metrics, source, heard.melody, note)
    number = count = None
    if choice.song:  # counted by date, as `play` and `progress` do: an old voice memo can be take 1 of 4
        takes = songs.songs()[choice.song]
        number, count = takes.index(dest) + 1, len(takes)
    rated, others = None, []
    if heard.metrics:
        rated = feedback.rated(heard.metrics, heard.melody, original)
        # Your best, among the takes sung and rated the same way (alone or not, on the melody or on the scale).
        others = [r for t in earlier if t.sung_along == note.sung_along
                  and (r := feedback.rated(t.metrics, t.melody, original))
                  and (r.comparison is None) == (rated.comparison is None)]
    filed = Filed(dest, songs.root, choice.song, number, count, rated, others, original,
                  bool(choice.song) and songs.has_original(choice.song))
    listener.filed(filed)
    return filed


# Takes a page sends

class _Deleted(Exception):
    """It's to be deleted, says the answer to which song it is."""


class _Stopped(Exception):
    """Zong stopped before the page said which song a take is."""


def _wanted(session: phone.Session, take: str) -> Callable[[], None]:
    """What raises _Deleted once the take is dropped."""
    def go_on() -> None:
        if session.dropped(take):
            raise _Deleted
    return go_on


def recover(songs: Library) -> IO | None:
    """Puts back among the takes waiting to be filed those that a Zong was stopped while filing, or recording. Only when no
    other Zong (`zong serve`, the app) has one running on this library, whose take in hand would be taken from
    it: that's told by a lock, held for as long as what's returned stays open."""
    lock = (songs.incoming / lib.LOCK).open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        return None
    songs.recover()
    return lock


@dataclass
class Sent:
    """A take a page sent, or one recorded in the app, for a Filer to file."""
    raw: Path
    heard: Heard | None = None  # once listened to, if its song isn't clear: it's asked once the others are filed
    ranked: list[tuple[str, float]] = field(default_factory=list)
    candidates: list[genius.Candidate] | None = None
    options: list[tuple[Choice, str, str]] | None = None  # once it's asked

    @property
    def id(self) -> str:
        return self.raw.name

    @property
    def filing(self) -> Path:
        """What it's called meanwhile: it isn't waiting, so `zong add` leaves it be."""
        return self.raw.with_name(f"{self.raw.name}.filing")


@dataclass
class Found:
    """A recording you already have, for a Filer to file: it's left where it is."""
    id: str  # in the page's session
    path: Path
    recorded: datetime
    source: str  # its lib.fingerprint()
    heard: Heard | None = None  # once listened to, if its song isn't clear: it's asked once the others are filed,
    ranked: list[tuple[str, float]] = field(default_factory=list)
    candidates: list[genius.Candidate] | None = None  # which may make it clear, without asking Genius again
    options: list[tuple[Choice, str, str]] | None = None  # once it's asked


class _Takes(queue.Queue):
    """Those to file. A new one isn't held up by a question left unanswered: the session is woken from it."""

    def __init__(self, session: phone.Session):
        super().__init__()
        self._session = session

    def put(self, *args, **kwargs) -> None:
        super().put(*args, **kwargs)
        self._session.wake()


class Filer(threading.Thread):
    """Files the takes a page sends, one at a time, in the order they came (each can help recognize the next), and
    the recordings Found. Those whose song isn't clear are asked about once there's nothing else to file."""

    def __init__(self, songs: Library, settings: config.Config, session: phone.Session, language: str | None,
                 listener: Listener):
        super().__init__(daemon=True)  # a second Ctrl+C mustn't wait for it
        self.songs, self.settings, self.session = songs, settings, session
        self.language, self.listener = language, listener
        self.takes: queue.Queue[Path | Found | None] = _Takes(session)
        self.busy = False

    def run(self) -> None:
        unsure: deque[Sent | Found] = deque()
        while True:
            try:
                given = self.takes.get(block=not unsure)
                if given is None:
                    break
                take, new = Sent(given) if isinstance(given, Path) else given, True
            except queue.Empty:
                take, new = unsure.popleft(), False
            self.busy = True
            try:
                file = file_found if isinstance(take, Found) else file_sent
                if not file(take, self.songs, self.settings, self.session, self.language, self.listener,
                            lambda: not self.takes.empty()):
                    if new:
                        unsure.append(take)
                    else:  # it's being asked: it's the first to go back to
                        unsure.appendleft(take)
            finally:
                self.busy = False
        for take in unsure:
            if take.heard:
                take.heard.take.unlink(missing_ok=True)
            if isinstance(take, Sent) and take.filing.exists():
                _put_back(take, self.session)


def _put_back(sent: Sent, session: phone.Session) -> None:
    """It waits to be filed another time."""
    sent.filing.rename(sent.raw)
    session.update(sent.id, status="kept", options=None, path=str(sent.raw))


def file_sent(raw: Path | Sent, songs: Library, settings: config.Config, session: phone.Session,
              language: str | None, listener: Listener, others: Callable[[], bool] = lambda: False) -> bool:
    """File a take a page sent, asking the page which song it is when that isn't clear. If it can't be filed,
    it's left waiting to be filed (by `zong add`, or the next `zong serve`). False if its song isn't clear and there
    are `others` to file first: it's to be given again."""
    sent = raw if isinstance(raw, Sent) else Sent(raw)
    take, filing, first = sent.id, sent.filing, sent.heard is None
    if first:
        try:
            sent.raw.rename(filing)
        except FileNotFoundError:
            if session.status(take):  # not deleted
                session.update(take, status="failed", error="it was filed on your Mac already, by zong add")
            return True
    if sent.options is None:
        session.update(take, status="filing", path=str(filing))
    go_on, later = _wanted(session, take), False
    try:
        go_on()
        note = songs.noted(filing)
        if first:
            recorded = raw_time(sent.raw)
            listener.filing_sent(recorded)
            sent.heard = (heard_there(filing, recorded, note.heard, songs, format_chosen(sent.raw)) if note.heard else
                          listen(filing, recorded, songs, language, True, listener, format_chosen(sent.raw), go_on=go_on,
                                 progress=lambda share: session.progress(take, share)))
        if note.heard:
            choice = choice_named(note.song or "", songs)
            choice.genius_id, choice.artist = note.heard.get("genius_id"), note.heard.get("artist")
        elif note.song:
            choice = Choice(note.song)
        elif sent.options is not None:
            choice = _asked(sent, session, songs)
        else:
            choice, sent.ranked, sent.candidates = recognize(sent.heard.lines, songs, settings.genius_token,
                                                             listener if first else Listener(), sent.candidates)
            if choice is None and others():
                later = True
                session.update(take, status="unsure")
                return False
            choice = choice or _ask(sent, songs, session, listener)
        go_on()
        filed = save(sent.heard, choice, songs, listener, lib.fingerprint(filing), note)
    except phone.Woken:
        later = True
        return False
    except _Stopped:
        _put_back(sent, session)
        return True
    except _Deleted:
        filing.rename(sent.raw)
        try:
            songs.discard(sent.raw)
        except OSError as e:
            session.update(take, status="failed", options=None, dropped=None, path=str(sent.raw), error=f"{e}. {session.waits}")
            return True
        if not session.dropped(take):  # else that's been said
            listener.deleted()
        session.remove(take)
        return True
    except Exception as e:  # whatever it was, the take isn't lost
        filing.rename(sent.raw)
        session.update(take, status="failed", options=None, path=str(sent.raw), error=f"{e}. {session.waits}")
        listener.filing_failed(str(e))
        return True
    finally:
        if sent.heard and not later:
            sent.heard.take.unlink(missing_ok=True)  # if it wasn't filed
    songs.forget(filing)
    if session.dropped(take):  # as it was being saved
        songs.delete_take(filed.song, filed.path.name)
        session.remove(take)
        return True
    session.update(take, status="filed", path=str(filed.path), result=report(filed, config.marks_now(settings)))
    return True


def _ask(take: Sent | Found, songs: Library, session: phone.Session, listener: Listener) -> Choice | None:
    """Asks the page which song the take is: see _asked()."""
    candidates = take.candidates
    take.options = song_options(take.ranked, candidates[0] if candidates else None, songs)
    listener.asking()
    return _asked(take, session, songs)


def _asked(take: Sent | Found, session: phone.Session, songs: Library) -> Choice | None:
    """Which song the page says the take is, of its options or not. None if it's to be skipped (only one that's "optional").
    Raises phone.Woken if there are others to file first."""
    options = take.options or []
    if (answer := session.ask(take.id, [f"{name} ({where})" for _, name, where in options])) is None:
        raise _Stopped
    if "delete" in answer:
        raise _Deleted
    if "skip" in answer:
        return None
    return (options[answer["option"]][0] if "option" in answer
            else Choice(None) if "unsorted" in answer else choice_named(answer["name"], songs))


def file_found(found: Found, songs: Library, settings: config.Config, session: phone.Session, language: str | None,
               listener: Listener, others: Callable[[], bool] = lambda: False) -> bool:
    """File a recording you already have. False if its song isn't clear, or while it's asked if there are `others` to file:
    it's to be given again."""
    first, go_on = found.heard is None, _wanted(session, found.id)
    if found.options is None:
        session.update(found.id, status="filing")
    try:
        go_on()
        if first:
            found.heard = listen(found.path, found.recorded, songs, language, True, listener, go_on=go_on,
                                 progress=lambda share: session.progress(found.id, share))
        if found.options is not None:
            choice = _asked(found, session, songs)
        else:
            choice, found.ranked, found.candidates = recognize(found.heard.lines, songs, settings.genius_token, listener,
                                                               found.candidates)
            if choice is None and (first or others()):
                session.update(found.id, status="unsure")
                return False
            choice = choice or _ask(found, songs, session, listener)
        go_on()
        if choice is None:
            songs.remember_skipped(found.source, found.path, "you skipped it")
            session.update(found.id, status="skipped")
        else:
            filed = save(found.heard, choice, songs, listener, found.source)
            session.update(found.id, status="filed", path=str(filed.path),
                           result=report(filed, config.marks_now(settings)))
    except phone.Woken:
        return False
    except _Deleted:  # yours is left where it is
        session.remove(found.id)
    except _Stopped:
        session.update(found.id, status="unsure")
    except Exception as e:
        session.update(found.id, status="failed", options=None, error=f"{str(e).splitlines()[-1] if str(e) else type(e).__name__}")
        listener.filing_failed(str(e))
    if found.heard:
        found.heard.take.unlink(missing_ok=True)  # if it wasn't filed
    return True


def report(filed: Filed, marks: zong_core.Marks) -> dict:
    """What a page shows of a take once it's filed: what the terminal says, as plain text."""
    result = {"song": filed.song or lib.UNSORTED, "take": filed.number, "of": filed.count, "notes": [], "furthest": [],
              "closest": []}
    if filed.rated is None:
        return result
    overall, details, compared = feedback.rating_parts(filed.rated, filed.earlier, marks)
    result["overall"] = overall
    result["rating"] = feedback.UNRATED if overall is None else " · ".join(
        [f"Rated {overall:.1f}/10", *details, *([compared] if compared else [])])
    if comparison := filed.rated.comparison:
        transposed, sitting, far, close = feedback.melody_points(comparison)
        result["notes"] = [note for note in (transposed, sitting) if note]
        result["furthest"], result["closest"] = (
            [{"time": feedback.clock(line.start), "text": line.text, "off": feedback.off(line)} for line in lines]
            for lines in (far, close))
        if not sitting and not far:
            result["notes"].append(feedback.ALL_CLOSE)
    elif filed.original:
        result["notes"] = [feedback.ON_THE_SCALE]
    return result
