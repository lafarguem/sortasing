"""The library on disk: one folder per song, one mp3 (or Apple Lossless m4a) per take.

Folders are the source of truth. Each take carries its transcript and rating in its own tags,
so moving a file to another folder (e.g. in Finder) re-files it, and renaming a folder
renames the song. A song's original (`zong original`) is kept in its folder too.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path

from mutagen import MutagenError
from mutagen.id3 import ID3, TALB, TDRC, TIT2, TXXX, ID3NoHeaderError
from mutagen.mp4 import MP4, AtomDataType, MP4FreeForm

from zong import audio, files, zong_core
from zong.melody import Melody
from zong.rating import Metrics

UNSORTED = "Unsorted"
FORMATS = ("mp3", "m4a")  # how takes are saved: mp3, or Apple Lossless (bigger, but exactly as recorded)
_INCOMING = ".incoming"
LOCK = ".filing.lock"  # in .incoming/: held while takes are being filed (filing.recover)
RAW_STAMP = "%Y-%m-%d_%H-%M-%S"  # how raw recordings waiting in .incoming/ are named: when they started
_STAMP = "%Y-%m-%d_%H-%M"
# The tags a take keeps what's known of it in. They're from when this was called Woodshed: takes filed then have them.
_TRANSCRIPT = "woodshed:transcript"
_GENIUS_ID = "woodshed:genius_id"
_ARTIST = "woodshed:original_artist"
_METRICS = "woodshed:metrics"
_SOURCE = "woodshed:source"  # fingerprint of the file the take was made from, so it's never filed twice
_MELODY = "woodshed:melody"  # its notes, words and chords, to compare it with the original's melody
_SUNG_ALONG = "zong:sung_along"  # there if it was sung over the song's original (along.py)
_SENT_AS = "zong:sent_as"  # what the phone app that recorded it calls it, for a take that comes from one
_ABOUT = ".about.json"  # in the folder of a song added before any take of it: who sings the original
_ORIGINAL = ".reference.json"  # in a song's folder, still under its former name: the melody its takes are rated against
_BAND, _VOICE = ".reference-band.mp3", ".reference-voice.mp3"  # the recording itself, to sing along to (along.py)
_FINDER_FILES = {".DS_Store"}  # Finder's own, left in any folder it shows
_SKIPPED = ".skipped.json"  # recordings found in folders and passed over, so they aren't checked again


@dataclass(frozen=True)
class Note:
    """What's known of a recording before it's listened to."""

    song: str | None = None
    sung_along: bool = False
    sent_as: str | None = None  # see Take
    heard: dict | None = None  # what the phone app heard in it, if it sorted it itself (filing.heard_there())


@dataclass
class Take:
    path: Path
    song: str
    transcript: str
    genius_id: int | None
    metrics: Metrics | None = None  # None until the take is rated
    source: str | None = None  # see fingerprint()
    melody: Melody | None = None  # None until it's needed (and read only when asked for: it's long)
    artist: str | None = None  # the original's, when Genius recognized the song
    sung_along: bool = False  # over the original: easier than alone, so not compared with those
    sent_as: str | None = None  # what the phone app that recorded it calls it


@dataclass
class Original:
    """The recording a song's takes are rated against."""

    melody: Melody | None  # None if it was analyzed by an older version, so it needs setting again
    file: str  # the recording, as it was given: a file, or a link it was downloaded from
    added: datetime
    title: str | None = None  # a download's title
    contour: list[float | None] | None = None  # its singer's pitch all through (along.contour()), to sing along to
    band: Path | None = None  # the recording without its singer, and its singer alone: None unless both are kept
    voice: Path | None = None
    tab: dict | None = None  # its melody as a tab writes it, laid over the recording (set_tab()), to sing along to
    lyrics: dict | None = None  # its lyrics as written, timed in the recording (set_lyrics()); None: not looked for

    @property
    def sung_along(self) -> bool:
        """Whether there's what singing along to it takes; an original set before v0.9 needs setting again."""
        return bool(self.melody and self.contour and self.band)

    def __str__(self) -> str:
        return f"{self.title} ({self.file})" if self.title else self.file


class _Mp3Tags:
    def __init__(self, path: Path):
        self._path = path
        try:
            self._file = ID3(path)
        except ID3NoHeaderError:  # a file that's never been tagged
            self._file = ID3()

    def __getitem__(self, desc: str) -> str:
        frames = self._file.getall(f"TXXX:{desc}")
        return frames[0].text[0] if frames else ""

    def __setitem__(self, desc: str, text: str) -> None:
        self._file.setall(f"TXXX:{desc}", [TXXX(encoding=3, desc=desc, text=text)])

    def describe(self, title: str, album: str, date: str) -> None:
        self._file.setall("TIT2", [TIT2(encoding=3, text=title)])
        self._file.setall("TALB", [TALB(encoding=3, text=album)])
        self._file.setall("TDRC", [TDRC(encoding=3, text=date)])

    def save(self) -> None:
        self._file.save(self._path)


class _M4aTags:
    def __init__(self, path: Path):
        self._file = MP4(path)
        if self._file.tags is None:
            self._file.add_tags()

    def __getitem__(self, desc: str) -> str:
        values = self._file.tags.get(f"----:com.apple.iTunes:{desc}")
        return bytes(values[0]).decode() if values else ""

    def __setitem__(self, desc: str, text: str) -> None:
        self._file.tags[f"----:com.apple.iTunes:{desc}"] = [MP4FreeForm(text.encode(), AtomDataType.UTF8)]

    def describe(self, title: str, album: str, date: str) -> None:
        self._file.tags["©nam"], self._file.tags["©alb"], self._file.tags["©day"] = [title], [album], [date]

    def save(self) -> None:
        self._file.save()


def _tags(path: Path) -> _Mp3Tags | _M4aTags:
    """A take's own tags: ID3 in an mp3, iTunes-style atoms in an m4a. describe() sets what music apps show."""
    return _M4aTags(path) if path.suffix.lower() == ".m4a" else _Mp3Tags(path)


def contents(folder: Path) -> list[Path]:
    """All that's in a library, hidden files too (each song's original, takes waiting to be filed). Not .incoming/ if
    no take is in it: it's made again as soon as a library is opened, even one that was renamed in Finder."""
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if p.name not in _FINDER_FILES and not (p.name == _INCOMING and _bare(p)))


def _bare(incoming: Path) -> bool:
    return incoming.is_dir() and all(p.name in {LOCK, *_FINDER_FILES} for p in incoming.iterdir())


def tidy(folder: Path) -> None:
    """Takes away a library's folder once nothing is left in it."""
    if not folder.is_dir() or contents(folder):
        return
    with suppress(OSError):
        if (folder / _INCOMING).is_dir():
            shutil.rmtree(folder / _INCOMING)
        for leftover in folder.iterdir():
            leftover.unlink()
        folder.rmdir()


def clashes(old: Path, new: Path) -> list[str]:
    """What's in the library `old` that the folder `new` already has something called the same as."""
    return [p.name for p in contents(old) if (new / p.name).exists()]


def move(old: Path, new: Path) -> None:
    """Moves a library to another folder, outside of it and without clashes(). Raises OSError if it stops halfway:
    what's moved is in `new`."""
    new.mkdir(parents=True, exist_ok=True)
    for entry in contents(old):
        shutil.move(entry, new / entry.name)
    tidy(old)


def is_take(path: Path) -> bool:
    return path.suffix.lower() in (".mp3", ".m4a") and not path.name.startswith(".")


def folder_name(name: str) -> str:
    return " ".join(re.sub(r"[/:\\]", "-", name).split()).strip(" .")


def alike(name: str) -> str:
    """What two names of the same song have in common, however they're typed: Finder writes "é" as an "e" and its accent."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).casefold())


def is_unsorted(name: str) -> bool:
    """Whether that's what the takes of no song go under: no song can be called that."""
    return alike(folder_name(name)) == alike(UNSORTED)


def take_time(path: Path) -> datetime | None:
    try:
        return datetime.strptime(path.stem[:16], _STAMP)
    except ValueError:
        return None


def _read(path: Path, song: str, melody: bool = False) -> Take:
    try:
        tags = _tags(path)
    except MutagenError:
        return Take(path, song, "", None)

    genius_id = tags[_GENIUS_ID]
    metrics = Metrics.from_json(tags[_METRICS]) if tags[_METRICS] else None
    return Take(path, song, tags[_TRANSCRIPT], int(genius_id) if genius_id.isdigit() else None, metrics,
                tags[_SOURCE] or None, Melody.from_json(tags[_MELODY]) if melody and tags[_MELODY] else None,
                tags[_ARTIST] or None, bool(tags[_SUNG_ALONG]), tags[_SENT_AS] or None)


def tilde(path: Path) -> str:
    """The path, with ~ for your home folder."""
    path = path.expanduser().resolve()
    return f"~/{path.relative_to(Path.home())}" if path.is_relative_to(Path.home()) else str(path)


def fingerprint(path: Path) -> str:
    """Tells a recording apart from any other, whatever it's called or wherever it's moved."""
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()[:32]


def trash(path: Path) -> None:
    """Moves a file to this Mac's Trash, from where it can be put back."""
    if (done := subprocess.run(["/usr/bin/trash", str(path)], capture_output=True, text=True)).returncode:
        raise OSError(f"{path.name} couldn't be put in the Trash ({done.stderr.strip()})")


def is_confident(lines: list[str], ranked: list[tuple[str, float]]) -> bool:
    """Enough lyrics were heard, and one song clearly matches them."""
    return zong_core.sure(lines, [score for _, score in ranked])


def raw_time(path: Path) -> datetime:
    """When a raw recording waiting to be filed was made: its name says (see Library.raw_path)."""
    try:
        return datetime.strptime(path.name[:19], RAW_STAMP)  # before any _2, or .m4a
    except ValueError:
        return audio.recorded_at(path)


class Library:
    def __init__(self, root: Path, take_format: str = "mp3"):
        self.root = root.expanduser()  # created by the first take filed there, not by reading it
        self.suffix = f".{take_format}"  # how new takes are saved: see FORMATS

    @property
    def incoming(self) -> Path:
        """Where raw recordings wait until they're filed."""
        path = self.root / _INCOMING
        path.mkdir(parents=True, exist_ok=True)
        return path

    def songs(self) -> dict[str, list[Path]]:
        """Song name -> its takes, oldest first."""
        if not self.root.is_dir():
            return {}
        folders = [p for p in self.root.iterdir()
                   if p.is_dir() and not p.name.startswith(".") and p.name != UNSORTED]
        return {f.name: _takes_in(f) for f in sorted(folders, key=lambda p: p.name.casefold())}

    def unsorted(self) -> list[Path]:
        return _takes_in(self.root / UNSORTED)

    def raw_path(self, started: datetime, chosen: str = "") -> Path:
        """A name for a new raw recording, among those waiting to be filed. `chosen` is the format it's to be saved
        in (".m4a"), if not the usual one. Until it's finished, it goes by the same name with the suffix
        .recording, so that it isn't taken for one waiting to be filed."""
        raw, n = self.incoming / f"{started:{RAW_STAMP}}{chosen}.wav", 2
        while raw.exists() or raw.with_suffix(".recording").exists():
            raw, n = self.incoming / f"{started:{RAW_STAMP}}_{n}{chosen}.wav", n + 1
        return raw

    def recover(self) -> None:
        """Puts among the takes waiting to be filed those that a Zong was stopped while filing, or while recording. Those
        still being recorded are left alone."""
        for stuck in self.incoming.glob("*.wav.filing"):
            stuck.rename(stuck.with_suffix(""))
        for path in self.incoming.glob("*.recording"):
            if not audio.cut_short(path):
                continue
            if path.stat().st_size > audio.Recording.HEADER_BYTES:
                path.rename(path.with_suffix(".wav"))
            else:
                path.unlink()
                self._note(path.with_suffix(".wav")).unlink(missing_ok=True)

    def waiting(self) -> list[Path]:
        """Raw recordings that couldn't be filed (e.g. filing crashed), oldest first."""
        return sorted((self.root / _INCOMING).glob("*.wav"))

    def note(self, raw: Path, note: Note) -> None:
        """Keeps what's known of a raw recording before it's listened to, beside it, until it's filed."""
        files.replace_text(self._note(raw), json.dumps(asdict(note), ensure_ascii=False))

    def noted(self, raw: Path) -> Note:
        """What note() kept, without its song if you don't have it anymore (unless the phone app sorted it: it may be new)."""
        try:
            note = Note(**json.loads(self._note(raw).read_text()))
            return note if note.heard else replace(note, song=note.song and self.find_song(note.song))
        except (OSError, ValueError, TypeError):
            return Note()

    def forget(self, raw: Path) -> None:
        """Deletes a raw recording that's filed, or has nothing in it."""
        for path in (raw, self._note(raw)):
            path.unlink(missing_ok=True)

    def discard(self, raw: Path) -> None:
        """Puts a raw recording you don't want in the Trash."""
        trash(raw)
        self.forget(raw)

    def _note(self, raw: Path) -> Path:
        return raw.with_name(f"{raw.name.removesuffix('.filing')}.json")

    def sources(self) -> dict[str, Path]:
        """The fingerprint of the file each take was made from -> the take (for takes that kept one)."""
        paths = [path for paths in self.songs().values() for path in paths] + self.unsorted()
        return {take.source: take.path for take in (_read(path, "") for path in paths) if take.source}

    def delete_take(self, song: str | None, file: str) -> Path | None:
        """Puts a song's take (or an unsorted one), by its file's name, in the Trash: where it was, None if it isn't there.
        It isn't added again from a folder it was found in."""
        path = next((path for path in (self.songs().get(song, []) if song else self.unsorted()) if path.name == file), None)
        if path is None:
            return None
        source = _read(path, "").source
        trash(path)
        if source:
            self.remember_skipped(source, path, "deleted")
        return path

    def sent(self, sent_as: str) -> tuple[str | None, int, Path] | None:
        """The song of the take the phone app calls that, which of its takes it is, from 1 (no song: which of the
        unsorted), and the take. None if there's none."""
        for title, paths in (*self.songs().items(), (None, self.unsorted())):
            for number, path in enumerate(paths, 1):
                if _read(path, "").sent_as == sent_as:
                    return title, number, path
        return None

    def skipped(self) -> dict[str, str]:
        """Fingerprints of recordings passed over in folders -> why (e.g. "no singing")."""
        try:
            return {source: entry["reason"] for source, entry in json.loads((self.root / _SKIPPED).read_text()).items()}
        except (FileNotFoundError, ValueError, KeyError, TypeError, AttributeError):
            return {}

    def remember_skipped(self, source: str, path: Path, reason: str) -> None:
        file = self.root / _SKIPPED
        try:
            entries = json.loads(file.read_text())
        except (FileNotFoundError, ValueError):
            entries = {}
        entries[source] = {"reason": reason, "file": str(path)}
        self.root.mkdir(parents=True, exist_ok=True)
        files.replace_text(file, json.dumps(entries, ensure_ascii=False, indent=1))

    def takes(self) -> list[Take]:
        return [_read(path, song) for song, paths in self.songs().items() for path in paths]

    def takes_of(self, song: str, melody: bool = False) -> list[Take]:
        """A song's takes, oldest first; with their melodies if asked."""
        return [_read(path, song, melody) for path in self.songs().get(song, [])]

    def take(self, path: Path, song: str) -> Take:
        return _read(path, song, melody=True)

    def save_metrics(self, path: Path, metrics: Metrics) -> None:
        self._save_tag(path, _METRICS, metrics.to_json())

    def save_melody(self, path: Path, melody: Melody) -> None:
        self._save_tag(path, _MELODY, melody.to_json())

    def add_song(self, name: str, artist: str | None = None) -> str:
        """A song to learn before recording a take of it: its folder, for its original. The one there already, if
        you have it. ValueError if a song can't be called that."""
        if song := self.find_song(name):
            return song
        song = folder_name(name)
        if not song or is_unsorted(song):
            raise ValueError("A song can't be called that.")
        (self.root / song).mkdir(parents=True)
        if artist:
            self.save_artist(song, artist)
        return song

    def remove_song(self, song: str) -> bool:
        """Takes away a song with no takes, and its original. Whether it did: not if anything else is in its folder."""
        folder = self.root / song
        ours = {_ABOUT, _ORIGINAL, _BAND, _VOICE, *_FINDER_FILES}
        if song not in self.songs() or any(p.name not in ours and not files.left_over(p) for p in folder.iterdir()):
            return False
        for path in folder.iterdir():
            path.unlink()
        folder.rmdir()
        return True

    def save_artist(self, song: str, artist: str) -> None:
        """Who sings the song's original, on each of its takes; beside its original if it has none."""
        takes = self.songs().get(song, [])
        for path in takes:
            self._save_tag(path, _ARTIST, artist)
        if not takes:
            files.replace_text(self.root / song / _ABOUT, json.dumps({"artist": artist}, ensure_ascii=False))

    def _save_tag(self, path: Path, desc: str, text: str) -> None:
        tags = _tags(path)
        tags[desc] = text
        tags.save()

    def has_original(self, song: str) -> bool:
        return (self.root / song / _ORIGINAL).is_file()

    def original_changed(self, song: str) -> int | None:
        """When its original was last written, to tell whether it has been since."""
        try:
            return (self.root / song / _ORIGINAL).stat().st_mtime_ns
        except OSError:
            return None

    def original(self, song: str) -> Original | None:
        try:
            data = json.loads((self.root / song / _ORIGINAL).read_text())
            band, voice = self.root / song / _BAND, self.root / song / _VOICE
            kept = band.is_file() and voice.is_file()
            return Original(Melody.from_json(json.dumps(data["melody"])), data["file"],
                            datetime.fromisoformat(data["added"]), data.get("title"), data.get("contour"),
                            band if kept else None, voice if kept else None, data.get("tab"), data.get("lyrics"))
        except (FileNotFoundError, ValueError, KeyError, TypeError):
            return None

    def set_original(self, song: str, melody: Melody, file: str, title: str | None = None,
                     contour: list[float | None] | None = None, stems=None) -> None:
        """With `contour` and `stems` (isolate.Stems), the recording is kept too, its singer apart from the rest,
        to sing along to."""
        data = {"file": file, "added": f"{datetime.now():%Y-%m-%dT%H:%M}", "melody": json.loads(melody.to_json())}
        if title:
            data["title"] = title
        if contour and stems is not None:
            data["contour"] = contour
            with self._parts(song) as (band, voice):
                audio.save_mp3(stems.accompaniment, stems.rate, band)
                audio.save_mp3(stems.vocals, stems.rate, voice)
        else:
            for name in (_BAND, _VOICE):  # an earlier original's
                (self.root / song / name).unlink(missing_ok=True)
        self._write_original(song, data)

    @contextmanager
    def _parts(self, song: str) -> Iterator[list[Path]]:
        """Where to make an original's band and voice: the ones there stay until both are ready."""
        with tempfile.TemporaryDirectory() as folder:
            made = [Path(folder) / name for name in (_BAND, _VOICE)]
            yield made
            for new in made:
                shutil.move(new, self.root / song / new.name)

    def original_data(self, song: str) -> dict | None:
        """All that's kept of its original but its recording, as it's written."""
        try:
            return json.loads((self.root / song / _ORIGINAL).read_text())
        except (FileNotFoundError, ValueError):
            return None

    def take_original(self, song: str, data: dict, band: Path, voice: Path) -> None:
        """An original set in the phone app (original_data()), with its recording: the song without its singer, and its
        singer alone. Raises audio.AudioError if that can't be played, ValueError if it isn't one."""
        if not (isinstance(data.get("melody"), dict) and isinstance(data.get("contour"), list) and Melody.from_json(json.dumps(data["melody"]))):
            raise ValueError("it has no melody")
        _ = str(data["file"]), datetime.fromisoformat(data["added"])  # a KeyError or ValueError if they aren't there
        with self._parts(song) as made:
            for part, new in zip((band, voice), made, strict=True):
                audio.to_mp3(part, new)
        self._write_original(song, data)

    def _data_to_change(self, song: str) -> dict:
        if (data := self.original_data(song)) is None:
            raise ValueError(f"“{song}” has no original anymore")
        return data

    def _write_original(self, song: str, data: dict) -> None:
        files.replace_text(self.root / song / _ORIGINAL, json.dumps(data, ensure_ascii=False, separators=(",", ":")))

    def set_tab(self, song: str, tab: dict | None) -> None:
        """The song's melody as a tab writes it: {"file", "track", "notes": [[start, end (in the original
        recording), semitones from A440]…], "share", "key"} (tab.Placed); None removes it. It goes with the
        original: setting another one drops it, as its notes are timed in that recording."""
        data = self._data_to_change(song)
        if tab is None:
            data.pop("tab", None)
        else:
            data["tab"] = tab
        self._write_original(song, data)

    def set_lyrics(self, song: str, lyrics: dict) -> None:
        """The song's lyrics as written, to show while singing along instead of the words heard in the recording:
        {"from": the page they're from, "lines": as along.written() times them (none: they weren't the
        recording's)}. They go with the original, as a tab does."""
        data = self._data_to_change(song)
        data["lyrics"] = lyrics
        self._write_original(song, data)

    def artist(self, song: str) -> str | None:
        """Who sings the original, as far as its latest takes say, or what you said when adding the song."""
        if artist := next((t.artist for t in reversed(self.takes_of(song)) if t.artist), None):
            return artist
        try:
            return json.loads((self.root / song / _ABOUT).read_text())["artist"]
        except (FileNotFoundError, ValueError, KeyError, TypeError):
            return None

    def genius_id(self, song: str) -> int | None:
        """The song Genius recognized the most of its takes as."""
        ids = [t.genius_id for t in self.takes_of(song) if t.genius_id]
        return max(set(ids), key=ids.count) if ids else None

    def remove_original(self, song: str) -> bool:
        """Whether there was one."""
        for name in (_BAND, _VOICE):
            (self.root / song / name).unlink(missing_ok=True)
        try:
            (self.root / song / _ORIGINAL).unlink()
        except FileNotFoundError:
            return False
        return True

    def find_song(self, name: str) -> str | None:
        wanted = alike(folder_name(name))
        return next((song for song in self.songs() if alike(song) == wanted), None)

    def song_for_genius_id(self, genius_id: int) -> str | None:
        return next((t.song for t in self.takes() if t.genius_id == genius_id), None)

    def words_heard(self, song: str) -> list[str]:
        """What it's recognized by: what was heard in each of its takes, or in its original if it has none yet."""
        if heard := [take.transcript for take in self.takes_of(song) if take.transcript]:
            return heard
        original = self.original(song)
        return [" ".join(original.melody.lines)] if original and original.melody else []

    def match(self, lines: list[str]) -> list[tuple[str, float]]:
        """Your songs, ranked by how many of this take's lyrics they share: those of their earlier takes, or of its
        original for a song with none yet (words_heard())."""
        return [(song.title, song.score) for song in zong_core.matches(lines, self.known()).ranked]

    def known(self) -> list[zong_core.Known]:
        """Your songs, by the words they're recognized by."""
        return [zong_core.Known(title=song, heard=heard) for song in self.songs() if (heard := self.words_heard(song))]

    def encode(self, src: Path, start: float, end: float, take_format: str | None = None) -> Path:
        """The playing part of `src` (from `start` to `end`, in seconds), encoded the way takes are saved here
        (or in `take_format`), into a new file among the recordings waiting (not one of them: those are wav).
        That file is what gets analyzed, then filed as is by add_take(), so analyzing the take again reads the
        same audio."""
        suffix = f".{take_format}" if take_format else self.suffix
        handle, name = tempfile.mkstemp(prefix="filing-", suffix=suffix, dir=self.incoming)
        os.close(handle)
        audio.export(src, Path(name), start, end)
        return Path(name)

    def add_take(self, take: Path, song: str | None, recorded: datetime, lines: list[str],
                 genius_id: int | None = None, artist: str | None = None, metrics: Metrics | None = None,
                 source: str | None = None, melody: Melody | None = None, note: Note = Note()) -> Path:
        """Tag a take from encode() and move it into the song's folder (or Unsorted), as <date>_<time>.mp3
        (or .m4a)."""
        folder = self.root / (song or UNSORTED)
        folder.mkdir(parents=True, exist_ok=True)
        stem, n = f"{recorded:{_STAMP}}", 2
        while (folder / f"{stem}.mp3").exists() or (folder / f"{stem}.m4a").exists():
            stem, n = f"{recorded:{_STAMP}}_{n}", n + 1

        tags = _tags(take)
        tags.describe(f"{song or 'Unsorted take'} ({recorded:%Y-%m-%d})", song or UNSORTED, f"{recorded:%Y-%m-%dT%H:%M}")
        tags[_TRANSCRIPT] = "\n".join(lines)
        for desc, value in ((_GENIUS_ID, genius_id and str(genius_id)), (_ARTIST, artist),
                            (_METRICS, metrics and metrics.to_json()), (_SOURCE, source),
                            (_MELODY, melody and melody.to_json()), (_SUNG_ALONG, note.sung_along and "yes"), (_SENT_AS, note.sent_as)):
            if value:
                tags[desc] = value
        tags.save()
        return take.rename(folder / f"{stem}{take.suffix}")


def _takes_in(folder: Path) -> list[Path]:
    """Oldest first: they're named by date."""
    return sorted(p for p in folder.glob("*") if is_take(p)) if folder.is_dir() else []
