"""What the desktop app (desktop/) runs: Zong, driven by JSON lines on stdin, answering with JSON lines on stdout.

It's told {"do": …}:
  hello                    say everything again (the window was reloaded)
  record / stop            record a take, then file it
  keep / discard  (take)   a take too short to be sure it's one, or one waiting to be filed: file it, or to the Trash
  answer  (take, answer)   which song a take is (see phone.Session.answer())
  file-waiting             file the takes waiting to be
  download                 the models, after "models"
  songs                    list them
  song  (title)            show one, first rating its takes that aren't
  add   (paths)            file recordings you already have, and those of songs in folders
  search  (title, artist)  look for a song's original on YouTube
  original  (title, link or file, artist, tab)   rate a song against that recording (its artist is kept); with
                           `tab`, then get the tab Songsterr has
  keep-original / drop-original  (title)   whether to use it, after "original" with `unlike`
  remove-original  (title)
  tab  (title, file, track)   sing along to that tab, or to another track of the one it has, or without either, to
                           the one Songsterr has
  wait-tab / stop-waiting  (title)   for the tab the To Zong bookmark sends from songsterr.com (songsterr.py)
  remove-tab  (title)
  phone  (on)              put up the page to record from your phone, or not any more; without `on`, as it was left
  add-song (title, artist)         a song to learn before any take of it: "added-song" comes back, with its title
  remove-song (title)              one with no takes
  delete-take (title, file)        to the Trash; without `title`, one of the unsorted
  microphones / microphone (name)  to pick the one to record with: "microphones" says which there are
  settings / save (settings, move)   move: whether to take the recordings along to another library

It says {"event": …}:
  ready  (library, microphone, recordings)   it can record; the kinds of files that can be added
  setup  (why)                     it can't, until what's wrong with the settings is put right
  models  (names, bytes)           it can't, until these are downloaded
  downloading  (done)              how much of them is, from 0 to 1; null if it stopped, and "error" says why
  recording / level (seconds, db) / recorded   level: also of what's sung along, with another microphone
  sung-lost                        that one is gone: the take ends there
  takes  (takes)                   those of this session (phone.Session; also "short": keep or discard it?)
  waiting  (count)                 takes recorded before, not filed
  step  (doing)                    what's going on, null when it's done
  songs  (songs) / song  (title, takes, lines, original, unrated): see shelf.py; again as takes get rated
  server  (url, key)               where Sing, Replay and Tune ask for what they show, and play and send (phone.py)
  videos  (title, artist, videos)  what YouTube has for it
  original  (title, and one of…)  doing: what's going on (share: how much is done, if that's known); said: it's done; why: it failed; unlike: its words aren't
                                   those of your takes, but maybe those of the song `unlike` names (or ""): use it?
                                   waiting: for the bookmark ("", or why the last tab it sent won't do)
  following  (title, share)        how much of listening to its original is done, from 0 to 1
  phone  (on, links, code, why)   whether it's up, where (the likeliest first), that as a QR code (rows of 0s and 1s)
  update  (version)                a newer version can be downloaded
  microphones  (microphones, chosen, usual)   those connected; the one to record with, None for the Mac's usual one
  settings  (settings, defaults) / saved / unsaved (why, moves)
  restart                          to be started again: the library is another
  note  (text) / done  (text)      what went on, and that what was asked is done
  error  (text)                    what couldn't be

It stops when stdin closes, so it never outlives the app for long: the take being filed is finished first, and the
others wait to be filed.
"""

import json
import os
import queue
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
from collections import Counter
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import asdict, fields
from datetime import datetime
from pathlib import Path

from mutagen import MutagenError

from zong import audio, config, feedback, filing, genius, library as lib, microphones, models, originals, phone, shelf, songsterr, youtube, ytdlp
from zong.library import Library
from zong.listener import Listener

LEVELS_PER_SECOND = 20
DOWNLOAD_EVERY = 0.5  # seconds between two looks at how far the models' download is


def _microphones() -> list[str]:
    import sounddevice as sd

    return [d["name"] for d in sd.query_devices() if d["max_input_channels"] > 0]


def _suggested_microphone() -> str | None:
    """The one `zong init` would suggest; None for the system's default if there's none."""
    import sounddevice as sd

    if not (names := _microphones()):
        return None
    default = sd.default.device[0]
    return microphones.suggest(names, microphones.connections(), None,
                               sd.query_devices(default)["name"] if default >= 0 else None)


# What's done apart from what the window waits for, and by which thread: what one is asked is done in turn.
_JOBS = {"songs": "window", "song": "window", "serve": "serve", "prepare": "window", "compare": "ahead", "settings": "window", "save": "window",
         "microphones": "sound", "microphone": "sound",
         "phone": "window",
         "add-song": "window", "remove-song": "window", "delete-take": "window", "discard": "window", "remove-original": "window", "remove-tab": "window", "drop-original": "window",
         "search": "online", "original": "online", "add": "files", "keep-original": "models", "tab": "models", "wait-tab": "window", "stop-waiting": "window"}
RELEASE = "https://api.github.com/repos/lafarguem/zong/releases/latest"


class _Failed(Exception):
    """Why something asked can't be done, as it's to be said."""


def _in_app(said: str) -> str:
    """What originals.keep_tab() says, for the app."""
    return said.replace(originals.TRACK_HINT, ": choose another under Melody track")


def _newer(version: str, than: str) -> bool:
    return [int(n) for n in version.split(".")] > [int(n) for n in than.split(".")]


class Session(phone.Session):
    """The takes recorded since the app opened: the window is sent them all whenever one changes."""

    waits = "The take is safe, and waiting to be filed"

    def __init__(self, say):
        super().__init__()
        self._say = say

    def add(self, raw: Path, started: datetime, seconds: float, status: str, song: str | None = None) -> str:
        take = super().add(raw, started, seconds, status, song)
        self.show()
        return take

    def add_found(self, take: str, path: Path, recorded: datetime, seconds: float, optional: bool) -> None:
        """A recording you already have. It's `optional` if it was only found in a folder: it can be skipped."""
        with self._changed:
            self._takes[take] = {"id": take, "started": recorded.isoformat(timespec="seconds"), "name": path.name,
                                 "path": str(path), "seconds": round(seconds, 2), "status": "waiting", "optional": optional}
        self.show()

    def update(self, take: str, **fields) -> None:
        super().update(take, **fields)
        self.show()

    def progress(self, take: str, share: float) -> None:
        super().progress(take, share)
        self._say("progress", take=take, share=share)

    def remove(self, take: str) -> None:
        super().remove(take)
        self.show()

    def show(self) -> None:
        with self._changed:  # so that they're sent in the order they changed
            self._say("takes", takes=self.takes())


class Window(Listener):
    def __init__(self, say):
        self._say = say

    @contextmanager
    def step(self, doing: str):
        self._say("step", doing=doing)
        try:
            yield
        finally:
            self._say("step", doing=None)

    def genius_failed(self, why: str) -> None:
        self._say("note", text=why)

    def deleted(self) -> None:
        self._say("done", text="Take deleted.")

    def outdated_original(self, song: str, original: lib.Original) -> None:
        self._say("note", text=f"The original of “{song}” is from an older version of Zong. Set it again to "
                               "rate your takes against its melody.")


class Referring(Window):
    """What setting a song's original says."""

    def __init__(self, say, title: str):
        super().__init__(say)
        self._title, self.notes = title, []
        self._share: float | None = None  # of listening to it, while it is

    @contextmanager
    def step(self, doing: str):
        self._say("original", title=self._title, doing=doing, share=self._share)
        yield

    def progress(self, share: float) -> None:
        self._share = share
        self._say("following", title=self._title, share=share)

    def original_kept(self, song: str, shown: str, lines: int, older: int) -> None:
        self.notes.append(f"Rated against the melody of {shown} from now on ({lines} lines heard).")

    def lyrics_failed(self, song: str, why: str) -> None:
        self.notes.append(f"Couldn't get the lyrics: {why}.")


class App:
    def __init__(self, say):
        self.say, self.session = say, Session(say)
        self._library: Library | None = None  # until it's set up
        self._files: filing.Filer | None = None
        self.microphone: str | None = None
        self._listening = threading.Lock()  # held while a take is recorded, or PortAudio started again
        self._recording: threading.Thread | None = None
        self._stop = threading.Event()
        self._why: dict | None = None  # why it can't record: what was said of it
        self._download: subprocess.Popen | None = None
        self._closing = threading.Event()
        self._open: str | None = None  # the song shown
        self._server: phone.Server | None = None  # for the window's Sing, Replay and Tune
        self._phones: phone.Server | None = None  # the page for your phone
        self._moving = False  # the library, to another folder: nothing else is to be done
        self._referring: set[str] = set()  # the songs whose original is being set
        self._unlike: dict[str, tuple] = {}  # those followed that may not be of the song, by its title
        self._recordings: dict[str, dict] = {}  # what was asked with "original" for those
        self._waiting: tuple[str, songsterr.Waiting] | None = None  # for the bookmark: for which song's tab
        self._adding = 0  # how many times recordings are being looked through
        self._added: dict[str, str] = {}  # the fingerprints of those given to the Filer -> their id in the session
        self._scratch: Path | None = None  # where downloads go: each is deleted once it's followed
        data, uv = os.environ.get("ZONG_DATA"), os.environ.get("ZONG_UV")  # from the app (main.rs)
        self._ytdlp = ytdlp.YtDlp(Path(data) / "yt-dlp", Path(uv)) if data and uv else None
        self._jobs = {name: queue.Queue() for name in sorted({*_JOBS.values()})}
        self._workers = {name: threading.Thread(target=self._work, args=(jobs,), daemon=True)
                         for name, jobs in self._jobs.items()}
        for worker in self._workers.values():
            worker.start()

    @property
    def songs(self) -> Library:
        if self._library is None:
            raise _Failed("Zong isn't set up yet.")
        return self._library

    @property
    def filer(self) -> filing.Filer:
        if self._files is None:
            raise _Failed("Zong isn't set up yet.")
        return self._files

    def open(self) -> None:
        try:
            if not config.exists():
                config.save(config.Config(device=_suggested_microphone()))
            settings = config.load()
        except config.Unreadable as e:
            return self._unready("setup", why=str(e))
        self.settings = settings
        settings.genius_token = os.environ.get("GENIUS_ACCESS_TOKEN") or settings.genius_token
        if settings.take_format not in lib.FORMATS:
            return self._unready("setup", why=f"take_format in {config.PATH} must be {' or '.join(lib.FORMATS)}.")
        if inconsistent := not settings.consistent():
            self.settings = settings = settings.with_usual_marks()
        self._library = Library(Path(os.environ.get("ZONG_DIR") or settings.library), settings.take_format)
        self.microphone = os.environ.get("ZONG_DEVICE") or settings.device
        self._lock = filing.recover(self.songs)
        self._files = filing.Filer(self.songs, settings, self.session, os.environ.get("ZONG_LANGUAGE"),
                                  Window(self.say))
        self.hello()
        if inconsistent:
            self.say("error", text="Your rating settings contradict each other, so takes are rated by the usual ones. Set them "
                                   "again in Settings.")
        self._jobs["online"].put(("news", {}))
        self._jobs["serve"].put(("serve", {}))
        self._jobs["window"].put(("prepare", {}))
        self._jobs["window"].put(("phone", {}))
        self._jobs["ahead"].put(("compare", {}))
        self._jobs["online"].put(("tabs", {}))
        threading.Thread(target=self._check_models, daemon=True).start()  # loads torch: not to be waited for

    def _check_models(self) -> None:
        try:
            models.check()
        except models.NotDownloaded as e:
            return self._unready("models", names=e.names, bytes=sum(models.SIZES.get(name, 0) for name in e.names))
        self.filer.start()

    def _unready(self, event: str, **why) -> None:
        self._why = {"event": event, **why}
        self.say(**self._why)

    def download(self) -> None:
        """Downloads the models, in a process of its own: this one has been told to stay offline."""
        if self._download or not self._why or self._why["event"] != "models":
            return
        online = {key: value for key, value in os.environ.items() if key != "HF_HUB_OFFLINE"}
        self._download = subprocess.Popen([sys.executable, "-m", "zong.models"], env=online,
                                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                          text=True, errors="replace")
        threading.Thread(target=self._follow_download, args=(self._download, self._why["bytes"]), daemon=True).start()

    def _follow_download(self, download: subprocess.Popen, size: int) -> None:
        said: list[str] = []
        reading = threading.Thread(target=lambda: said.extend(download.stderr), daemon=True)
        reading.start()
        before = models.downloaded_bytes()
        while download.poll() is None:
            self.say("downloading", done=min(0.99, max(0, models.downloaded_bytes() - before) / max(size, 1)))
            time.sleep(DOWNLOAD_EVERY)
        reading.join()
        self._download = None
        if download.returncode:
            why = next((line.strip() for line in reversed(said) if line.strip()), "it stopped")
            self.say("downloading", done=None)
            return self.say("error", text=f"The download failed: {why}")
        self._why = None
        self.hello()
        self._check_models()

    def hello(self) -> None:
        if self._why:
            return self.say(**self._why)
        if self._library is None:
            return
        self.say("ready", library=str(self.songs.root), microphone=self.microphone,
                 recordings=sorted(suffix[1:] for suffix in filing.AUDIO_SUFFIXES))
        self.session.show()
        self.count_waiting()
        self._say_server()
        if self._recording and self._recording.is_alive():
            self.say("recording")

    def count_waiting(self) -> None:
        """Takes waiting to be filed that nothing is being done with. Those recorded before the app opened are listed too."""
        left = self._left()
        for path, recorded, _ in left:
            if self.session.status(path.name) is None:
                self.session.add(path, recorded, audio.seconds(path), "kept", self.songs.noted(path).song)
        self.say("waiting", count=len(left))

    def _left(self) -> list[tuple[Path, datetime, str]]:
        return [found for found in filing.waiting(self.songs)
                if self.session.status(found[0].name) in (None, "failed", "kept")]

    def do(self, asked: dict) -> None:
        """Does what the window asks. Anything it can't make sense of is ignored."""
        what, take = asked.get("do"), asked.get("take")
        if what == "hello":
            self.hello()
        elif what == "stop":  # even if it was found meanwhile that the models are missing
            self._stop.set()
        elif what == "download":
            self.download()
        elif self._library is None or self._moving:
            return
        elif what in _JOBS:
            if what == "song":
                self._open = asked.get("title")
            elif what in ("original", "tab", "keep-original", "wait-tab"):
                if (title := asked.get("title")) in self._referring:
                    return
                self._referring.add(title)
            elif what == "add":
                self._adding += 1
            self._jobs[_JOBS[what]].put((what, {key: value for key, value in asked.items() if key != "do"}))
        elif self._why:
            return
        elif what == "record":
            self.record()
        elif what == "answer":
            self.session.answer(take, asked.get("answer"))
        elif what == "keep" and take and self.session.status(take) in ("short", "kept", "failed") and (raw := self.songs.incoming / take).exists():
            self._file(raw)
            self.count_waiting()
        elif what == "file-waiting":
            for path, _, _ in self._left():
                self._file(path)
            self.count_waiting()

    def record(self) -> None:
        if self._recording and self._recording.is_alive():
            return
        self._stop.clear()
        self._recording = threading.Thread(target=self._record)
        self._recording.start()

    def _record(self) -> None:
        device, names = self.microphone, self._list_microphones()
        if device and not device.isdigit() and names and not any(device.casefold() in name.casefold() for name in names):
            self.say("note", text=f"“{device}” isn't connected, so this take uses the default microphone.")
            device = None
        with self._listening:
            self._capture(device)

    def _capture(self, device: str | None) -> None:
        import sounddevice as sd

        from zong import recorder

        started = datetime.now()
        raw = self.songs.raw_path(started)
        recording = raw.with_suffix(".recording")  # not waiting to be filed until it's finished
        self.say("recording")
        try:
            recorder.capture(recording, int(device) if device and device.isdigit() else device, 1, self._stop.is_set,
                             self._levels())
        except recorder.MicrophoneLost:
            self.say("error", text=f"“{device or 'Your default microphone'}” stopped sending sound, so the recording ended "
                                   "there. What came before is kept.")
        except (ValueError, OSError, sd.PortAudioError) as e:
            self.say("error", text=f"Can't record from “{device or 'your default microphone'}”: {e}.")
            if not recording.exists() or recording.stat().st_size < 100:  # nothing but a header
                recording.unlink(missing_ok=True)
                return
        finally:
            if recording.exists():
                recording.rename(raw)
            self.say("recorded")
        self._sort(raw, started)

    def _levels(self) -> Callable[[float, float], None]:
        """Says how long a take has been recorded and how loud it is, often enough to be shown."""
        last, peak = 0.0, -120.0

        def heard(seconds: float, db: float) -> None:
            nonlocal last, peak
            peak = max(peak, float(db))
            if seconds - last >= 1 / LEVELS_PER_SECOND:
                self.say("level", seconds=round(seconds, 2), db=round(peak, 1))
                last, peak = seconds, -120.0

        return heard

    def _capture_sung(self, microphone: str, dest: Path, stopped: Callable[[], bool], heard: Callable[[float, float], None]) -> None:
        """Records what's sung along with another microphone than the one the window listens to (along.Capture)."""
        import sounddevice as sd

        from zong import recorder

        names = self._list_microphones()
        if names and microphone not in names:
            raise _Failed(f"“{microphone}” isn't connected")
        if not self._listening.acquire(timeout=5):
            raise _Failed("another take is being recorded")
        said, any_sound = self._levels(), False

        def told(seconds: float, db: float) -> None:
            nonlocal any_sound
            any_sound = True
            heard(seconds, db)
            said(seconds, db)

        try:
            recorder.capture(dest, microphone, 1, stopped, told)
        except recorder.MicrophoneLost:
            if not any_sound:
                raise _Failed(f"“{microphone}” isn't sending any sound") from None
            self.say("error", text=f"“{microphone}” stopped sending sound, so the recording ended there. What came before is kept.")
            self.say("sung-lost")
        except (ValueError, OSError, sd.PortAudioError) as e:
            raise _Failed(f"can't record from “{microphone}”: {e}") from None
        finally:
            self._listening.release()

    def _sort(self, raw: Path, started: datetime) -> None:
        """Files a take just recorded, unless it's silent; if it's short, that's asked first."""
        samples = audio.load(raw)
        if filing.silent(samples):
            self.songs.forget(raw)
            self.say("error", text="The recording was silent, so it wasn't kept. Check that Zong can use the "
                                   "microphone in System Settings → Privacy & Security → Microphone.")
            return
        playing = filing.playing_seconds(samples, *audio.playing_bounds(samples))
        short = playing < filing.MIN_TAKE_SECONDS
        self.session.add(raw, started, playing, "short" if short else "waiting", self.songs.noted(raw).song)
        if not short:
            self.filer.takes.put(raw)

    def _file(self, raw: Path) -> None:
        self.session.update(raw.name, status="waiting")
        self.filer.takes.put(raw)

    def _work(self, jobs: queue.Queue) -> None:
        while (job := jobs.get()) is not None:
            what, asked = job
            if self._closing.is_set():
                continue
            try:
                getattr(self, f"_{what.replace('-', '_')}")(**asked)
            except (Exception, SystemExit) as e:  # said, and the window goes on: config's are for the terminal, which they stop
                traceback.print_exc()
                self.say("error", text=f"That didn't work: {e}")

    def _songs(self) -> None:
        self.say("songs", songs=shelf.songs(self.songs, self.settings.marks()))

    def _prepare(self) -> None:
        """What the views show, before they're opened."""
        self._settings()
        self.say("songs", songs=shelf.songs(self.songs, self.settings.marks(), at_once=True))

    def _compare(self) -> None:
        """Compares every take with its song's original ahead of its being looked at, the latest of each first."""
        marks = self.settings.marks()
        shelf.songs(self.songs, marks)
        self._jobs["window"].put(("songs", {}))
        for title in self.songs.songs():
            if self._closing.is_set():
                return
            try:
                shelf.song(self.songs, title, marks, Listener())
            except Exception:  # it's said when the song is opened
                traceback.print_exc()

    def _tabs(self) -> None:
        """Lays again the tabs an older Zong laid, as it does better since."""
        for title in originals.outdated_tabs(self.songs):
            if self._closing.is_set():
                return
            if title in self._referring:  # another is being set
                continue
            self._referring.add(title)
            try:
                originals.refresh_tab(self.songs, title, Listener())
            finally:
                self._referring.discard(title)

    def _song(self, title: str | None) -> None:
        if title is None:  # none is looked at any more
            return
        if title not in self.songs.songs():
            return self._songs()
        todo = shelf.unrated(self.songs, title)
        self._show_song(title, len(todo), Window(self.say))
        if todo and not self._why:  # the models are there
            self._jobs["models"].put(("rate", {"title": title}))

    def _add_song(self, title: str, artist: str | None = None) -> None:
        try:
            new = self.songs.find_song(title) is None
            self.say("added-song", title=self.songs.add_song(title, artist), new=new)
        except (ValueError, OSError) as e:
            self.say("added-song", why=str(e))

    def _remove_song(self, title: str) -> None:
        if title in self._referring:
            return self.say("error", text="Its original is still being set. Try again once that's done.")
        if not self.songs.remove_song(title):
            self.say("error", text="Only songs with no takes can be removed here. Use Finder for the others.")
        self._songs()

    def _delete_take(self, file: str, title: str | None = None) -> None:
        if (path := self.songs.delete_take(title, file)) is None:
            self.say("error", text="That take isn't there anymore.")
        else:
            self.session.forget(path)
            Window(self.say).deleted()
        self._refresh()

    def _discard(self, take: str) -> None:
        """A take of this session that isn't filed."""
        if self.session.status(take) in (None, "filed"):
            return
        phone.discard(self.session, self.songs, take)
        Window(self.say).deleted()
        self.count_waiting()

    def _refresh(self) -> None:
        """Shows the library again, as it is now."""
        self._songs()
        self._song(self._open)

    def _show_song(self, title: str, unrated: int, listener: Listener) -> None:
        self.say("song", unrated=unrated, **shelf.song(self.songs, title, self.settings.marks(), listener))

    def _rate(self, title: str) -> None:
        window, silent = Window(self.say), Listener()
        todo = shelf.unrated(self.songs, title)
        needs_melody = bool((original := self.songs.original(title)) and original.melody)
        for i, take in enumerate(todo, 1):
            if self._closing.is_set() or self._open != title:  # another is looked at: the rest, the next time
                return
            if not take.path.exists():  # deleted meanwhile
                continue
            try:
                with window.step(f"Rating take {i} of {len(todo)}…"):
                    feedback.rate(self.songs, [take], silent, with_melody=needs_melody)
            except (audio.AudioError, MutagenError, OSError):  # the others can be, all the same
                self.say("error", text=f"{take.path.name} can't be read, so it isn't rated. It may be damaged.")
            self._show_song(title, len(todo) - i, silent)

    def _add(self, paths: list[str]) -> None:
        try:
            if self._why:
                return self.say("error", text="Finish the one-time download first.")
            window, tally = Window(self.say), Counter()
            found = filing.recordings([path for path in map(Path, paths) if path.exists()], self.songs)
            filed, passed_over = self.songs.sources(), self.songs.skipped()
            for i, (path, recorded, kind) in enumerate(found, 1):
                if self._closing.is_set():
                    return
                with window.step(f"Checking {path.name} ({i} of {len(found)})…"):
                    tally[self._add_one(path, recorded, kind == "folder", filed, passed_over)] += 1
        finally:
            self._adding -= 1
        adding = tally.pop("", 0)
        left_out = ", ".join(f"{count} {why}" for why, count in tally.most_common())
        self.say("note", text=("No recordings found there." if not found else
                               f"{adding} recording{'' if adding == 1 else 's'} to file"
                               f"{f' (left out: {left_out})' if left_out else ''}."))

    def _add_one(self, path: Path, recorded: datetime, in_folder: bool, filed: dict, passed_over: dict) -> str:
        """Gives it to the Filer, or says why not."""
        try:
            source = lib.fingerprint(path)
            before = self._added.get(source)
            if source in filed or (before and self.session.status(before) not in ("failed", "skipped", None)):
                return "already filed"
            if in_folder:
                if source in passed_over:
                    return passed_over[source]
                with models.using:
                    why = filing.why_not_a_song(path, Listener())
                if why:
                    self.songs.remember_skipped(source, path, why)
                    return why
            seconds = len(audio.load(path)) / audio.SAMPLE_RATE
        except (audio.AudioError, OSError):
            return "unreadable"
        take = self._added[source] = f"added-{secrets.token_hex(4)}"
        self.session.add_found(take, path, recorded, seconds, in_folder)
        self.filer.takes.put(filing.Found(take, path, recorded, source))
        return ""

    def _search(self, title: str, artist: str | None = None) -> None:
        listener = Referring(self.say, title)
        artist = artist or self.songs.artist(title)
        query = f"{artist} {title}" if artist else title

        def search() -> list[youtube.Video]:
            with listener.step(f"Looking for “{query}” on YouTube…"):
                return youtube.search(f"{query} official audio")

        try:
            videos = ytdlp.getting(self._ytdlp, listener, search)
        except Exception as e:
            return self._unset(title, e, "Couldn't search YouTube: ")
        self.say("videos", title=title, artist=artist, videos=[
            {"link": video.url, "title": video.title, "channel": video.channel, "about": video.description,
             "length": feedback.clock(video.seconds) if video.seconds else None} for video in videos])

    def _original(self, title: str, link: str | None = None, file: str | None = None,
                  artist: str | None = None, tab: bool = False, anyway: bool = False) -> None:
        self._recordings[title] = {"link": link, "file": file, "tab": tab}
        listener, video = Referring(self.say, title), None
        try:
            if self._why:
                raise _Failed("Finish the one-time download first.")
            if title not in self.songs.songs():
                raise _Failed("That song is no longer in your library.")
            if link:
                if not link.startswith(("https://", "http://")):
                    raise _Failed("That isn't a link.")
                self._scratch = self._scratch or Path(tempfile.mkdtemp(prefix="zong-"))
                folder = Path(tempfile.mkdtemp(dir=self._scratch))

                def download() -> tuple[Path, str]:
                    with listener.step("Downloading the recording…"):
                        return youtube.download(link, folder)
                recording, video = ytdlp.getting(self._ytdlp, listener, download)
                if artist and artist != self.songs.artist(title):
                    self.songs.save_artist(title, artist)
            else:
                recording = Path(file).expanduser()
        except Exception as e:
            return self._unset(title, e, "Couldn't download it: ")
        self._jobs["models"].put(("follow", {"title": title, "recording": recording, "video": video,
                                             "source": link or lib.tilde(recording), "tab": tab, "anyway": anyway}))

    def _follow(self, title: str, recording: Path, video: str | None, source: str, tab: bool,
                anyway: bool) -> None:
        try:
            sung, contour, stems = originals.follow(recording, os.environ.get("ZONG_LANGUAGE"),
                                                    Referring(self.say, title))
            followed = (sung, contour, stems, source, video or recording.name, video)
            unlike, likeliest = (False, None) if anyway else originals.sings_something_else(self.songs, title, sung)
            if unlike:
                self._unlike = {title: followed}  # only the last: it's the whole recording, the others are got again
                self._referring.discard(title)
                return self.say("original", title=title, unlike=likeliest or "")
        except originals.TooFewWords as e:
            return self._unset(title, f"Only {e.words} words could be heard, too few to follow the melody.")
        except Exception as e:
            return self._unset(title, e, "That recording can't be used: ")
        finally:
            if self._scratch and recording.is_relative_to(self._scratch):
                shutil.rmtree(recording.parent, ignore_errors=True)
        self._keep(title, followed, tab)

    def _keep_original(self, title: str) -> None:
        asked = self._recordings.get(title)
        if followed := self._unlike.pop(title, None):
            self._keep(title, followed, asked["tab"])
        elif asked:
            self._jobs["online"].put(("original", {"title": title, **asked, "anyway": True}))
        else:
            self._unset(title, "Choose the recording again.")

    def _drop_original(self, title: str) -> None:
        self._unlike.pop(title, None)

    def _keep(self, title: str, followed: tuple, tab: bool) -> None:
        listener = Referring(self.say, title)
        try:
            sung, contour, stems, source, shown, name = followed
            originals.keep(self.songs, title, sung, contour, stems, source, shown, name, self.settings.genius_token, listener)
            if tab:
                said, why = originals.find_on_songsterr(self.songs, title, self.songs.original(title).contour, None, listener)
                listener.notes.append(_in_app(said) if said else f"No tab: {why.rstrip('.')}.")
        except Exception as e:
            return self._unset(title, e)
        self._set(title, " ".join(listener.notes))

    def _tab(self, title: str, file: str | None = None, track: str | None = None) -> None:
        from zong import tab as tabs

        listener = Referring(self.say, title)
        try:
            original = self.songs.original(title)
            if not (original and original.contour):
                raise _Failed("Set the original first, then add a tab.")
            source = original.tab["file"] if track and original.tab else None
            if source and (tab_id := songsterr.song_id(source)):
                with listener.step("Getting the tab from Songsterr…"):
                    tab = songsterr.fetch(tab_id)
                said, why = originals.lay_songsterr(self.songs, title, tab, original.contour, track, listener)
            elif file or source:
                path = Path(file or source).expanduser()
                with listener.step("Looking for the melody in the tab…"):
                    placed = tabs.place(tabs.tracks(path), original.contour, track)
                said = placed and originals.keep_tab(self.songs, title, placed, lib.tilde(path), path.name)
                why = originals.not_the_melody(path.name, title, track)
            else:
                said, why = originals.find_on_songsterr(self.songs, title, original.contour, None, listener)
        except Exception as e:
            return self._unset(title, e, "That tab can't be used: ")
        if not said:
            return self._unset(title, why)
        self._set(title, _in_app(said))

    def _wait_tab(self, title: str) -> None:
        """Waits for a tab from the bookmark, and opens the page that tells how it's used. One song's at a time."""
        import webbrowser

        from zong import tab as tabs

        if self._waiting:
            self._stop_waiting(self._waiting[0])
        listener, original = Referring(self.say, title), self.songs.original(title)
        if not (original and original.contour):
            return self._unset(title, "Set the original first, then add a tab.")

        def received(sent) -> tuple[bool, str]:
            try:
                said, why = originals.lay_songsterr(self.songs, title, songsterr.song(sent), original.contour, None, listener)
            except tabs.TabError as e:
                said, why = None, f"Can't read it: {e}."
            if not said:
                self.say("original", title=title, waiting=why)
                return False, f"{why} Try another tab."
            self._waiting = None
            self._set(title, _in_app(said))
            return True, f"✓ {_in_app(said)}"

        artist = self.songs.artist(title)
        page = songsterr.page(title, f"{artist} {title}" if artist else title, stop="click Stop waiting in Zong",
                              again="choose the tab again in Zong")
        try:
            server = songsterr.Waiting(songsterr.PORT, page, received)
        except OSError as e:
            return self._unset(title, f"Can't wait for a tab: {e.strerror or e}. Is zong already "
                                      "waiting for one in a terminal?")
        server.see = ""

        def wait() -> None:
            server.serve_forever()
            server.server_close()

        self._waiting = title, server
        threading.Thread(target=wait, daemon=True).start()
        self.say("original", title=title, waiting="")
        webbrowser.open(f"http://127.0.0.1:{songsterr.PORT}/")

    def _stop_waiting(self, title: str) -> None:
        if self._waiting and self._waiting[0] == title:
            _, server = self._waiting
            self._waiting = None
            server.shutdown()
            server.server_close()  # its port may be needed right away
            self._set(title, "")

    def _remove_original(self, title: str) -> None:
        self.songs.remove_original(title)
        self._set(title, "Original removed.")

    def _remove_tab(self, title: str) -> None:
        if (original := self.songs.original(title)) and original.tab:
            self.songs.set_tab(title, None)
            originals.time_lyrics(self.songs, title)
        self._set(title, "Tab removed.")

    def _set(self, title: str, said: str) -> None:
        self._referring.discard(title)
        self.say("original", title=title, said=said)
        if self._open == title:
            self._song(title)

    def _unset(self, title: str, why, otherwise: str = "") -> None:
        """Says why the song's original wasn't set."""
        self._referring.discard(title)
        if self._closing.is_set():
            return
        if isinstance(why, Exception) and not isinstance(why, _Failed):
            if not isinstance(why, youtube.YouTubeError | audio.AudioError):
                traceback.print_exception(why)
            why = otherwise + (str(why).splitlines()[-1] if str(why) else type(why).__name__)
        self.say("original", title=title, why=str(why))

    def _news(self) -> None:
        """Whether a newer version of the app can be downloaded."""
        version = os.environ.get("ZONG_APP_VERSION", "")
        if not version or version == "0.0.0":  # built here, not released
            return
        try:
            request = urllib.request.Request(RELEASE, headers={"User-Agent": "zong"})
            with urllib.request.urlopen(request, timeout=10) as response:
                release = json.load(response)
            latest = release["tag_name"].removeprefix("v")
            if any(asset["name"].endswith(".dmg") for asset in release["assets"]) and _newer(latest, version):
                self.say("update", version=latest)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass  # offline, say: the next time

    def _serve(self) -> None:
        from zong import along

        self._server = phone.Server(self.songs, secrets.token_urlsafe(16), None, None, 0, lambda *take: None,
                                    sing=along.Session(lambda title: originals.to_sing_along(self.songs, title),
                                                       lambda: originals.sung_along(self.songs),
                                                       songs=self.songs, recorded=self._sort, capture=self._capture_sung),
                                    replay=originals.replayed(self.songs, lambda title, number: None))
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self._say_server()

    def _say_server(self) -> None:
        if self._server:
            self.say("server", url=f"http://127.0.0.1:{self._server.server_port}/", key=self._server.secret)

    def _phone(self, on: bool | None = None) -> None:
        if on is not None:
            self.settings.phone = on
            saved = config.load()
            saved.phone = on
            config.save(saved)
        why = None
        if not self.settings.phone:
            self._stop_phone()
        elif self._phones is None:
            try:
                self._phones = self._serve_phone()
                threading.Thread(target=self._phones.serve_forever, daemon=True).start()
            except OSError as e:
                why = f"Can't use port {phone.PORT}: {e.strerror or e}. Is zong serve running in a terminal?"
        if self._phones is None:
            return self.say("phone", on=False, why=why)
        import segno

        links = [f"https://{host}:{phone.PORT}/?key={self._phones.secret}"
                 for host in (*phone.addresses(), phone.name()) if host]
        code = phone.code(links[0], self._certificate)
        self.say("phone", on=True, links=links, code=["".join(str(int(bool(dark))) for dark in row) for row in
                                                      segno.make(code, error="l").matrix_iter(border=2)])

    def _serve_phone(self) -> phone.Server:
        from zong import along

        cert, key, secret = phone.credentials(config.PATH.parent / "phone")
        self._certificate = cert
        return phone.Server(self.songs, secret, cert, key, phone.PORT,
                            lambda raw, seconds, waiting: self.filer.takes.put(raw), self.session, filing=True,
                            sing=along.Session(lambda title: originals.to_sing_along(self.songs, title),
                                               lambda: originals.sung_along(self.songs)),
                            replay=originals.replayed(self.songs, lambda title, number: None),
                            marks=self.settings.marks, from_app=True,
                            settings=self.settings,
                            changed=lambda: self._jobs["window"].put(("refresh", {})))

    def _stop_phone(self) -> None:
        if self._phones:
            stopping, self._phones = self._phones, None
            stopping.close_pages()  # the page says so
            stopping.shutdown()
            stopping.server_close()

    def _settings(self) -> None:
        saved, defaults = asdict(self.settings), asdict(config.Config())
        for values in (saved, defaults):
            values["genius_token"] = bool(values["genius_token"])  # whether there's one: it isn't shown
        self.say("settings", settings=saved, defaults=defaults)

    def _list_microphones(self) -> list[str]:
        """Those connected now. PortAudio only sees one plugged in since once it's started again, which a take being
        recorded wouldn't survive: they're then as they were."""
        import sounddevice as sd

        if self._listening.acquire(blocking=False):
            try:
                sd._terminate()
                sd._initialize()
                return _microphones()
            except sd.PortAudioError:
                return []  # recording then says why
            finally:
                self._listening.release()
        return _microphones()

    def _microphones(self) -> None:
        import sounddevice as sd

        names, connections = self._list_microphones(), microphones.connections()
        default = sd.default.device[0]
        usual = sd.query_devices(default)["name"] if names and default >= 0 else None
        self.say("microphones", chosen=self.microphone, usual=usual,
                 microphones=[{"name": name, "note": microphones.describe(connections.get(name, ""))} for name in names])

    def _microphone(self, name: str | None) -> None:
        """The one to record with from now on."""
        saved = config.load()
        saved.device = self.settings.device = self.microphone = name
        config.save(saved)

    def _save(self, settings: dict, move: bool | None = None) -> None:
        """Saves what's changed of the settings. `move` is only known once it's been asked: "unsaved" with `moves`
        asks it."""
        before = self.settings
        known = {f.name for f in fields(config.Config)}
        changed = config.Config(**{**asdict(config.load()), **{key: value for key, value in settings.items() if key in known}})
        for key in config.MARKS:
            if isinstance(getattr(changed, key), bool) or not isinstance(getattr(changed, key), int | float):
                return self.say("unsaved", why="Enter a number in every field.")
        if not changed.consistent():
            return self.say("unsaved", why="Each 10/10 value must be below its 0/10 value, and the weight of pitch "
                                           "between 0 and 100%.")
        if changed.take_format not in lib.FORMATS or not str(changed.library).strip():
            return self.say("unsaved", why="Choose a folder and a format.")
        if changed.genius_token and changed.genius_token != before.genius_token:
            try:
                genius.search("hello", changed.genius_token)
            except genius.InvalidToken:
                return self.say("unsaved", why="Genius rejected that token.")
            except genius.GeniusError as e:
                self.say("note", text=f"{e}. The token was saved without being checked.")
        old, new = Path(before.library).expanduser(), Path(changed.library).expanduser()
        elsewhere = old.resolve() != new.resolve()
        if elsewhere and (why := self._why_stay(old, new, move)):
            return self.say("unsaved", **why)
        if elsewhere:
            self._moving, self._open = True, None
            self._stop_phone()
            try:
                if move:
                    with Window(self.say).step("Moving your recordings…"), models.using:  # not one being rated
                        if self._lock:
                            self._lock.close()
                        lib.move(old, new)
                new.mkdir(parents=True, exist_ok=True)
                lib.tidy(old)
            except OSError as e:
                self._moving, self._lock = False, filing.recover(self.songs)
                self._phone()
                return self.say("unsaved", why=f"Couldn't change the folder: {e}. What was already moved is in {new}, "
                                               f"the rest is still in {old}.")
        config.save(changed)
        for field in fields(config.Config):  # the Filer has the same settings
            setattr(before, field.name, getattr(changed, field.name))
        before.genius_token = os.environ.get("GENIUS_ACCESS_TOKEN") or before.genius_token
        self.microphone, self.songs.suffix = changed.device, f".{changed.take_format}"
        self.say("restart" if elsewhere else "saved")
        if not elsewhere:
            self.hello()

    def _why_stay(self, old: Path, new: Path, move: bool | None) -> dict | None:
        """Why the library can't go to another folder (yet)."""
        if (self._recording and self._recording.is_alive()) or any(
                take["status"] in ("short", "waiting", "filing", "question", "unsure") for take in self.session.takes()
                ) or self._adding or self._referring or (self._server and self._server.sing.recording):
            return {"why": "Zong is still working on a take or an original. Change the folder once it's done."}
        if not lib.contents(old):
            return None
        if move is None:
            return {"moves": True, "why": f"Move your recordings from {old} too? Zong won't see them there."}
        if move and new.resolve().is_relative_to(old.resolve()):
            return {"why": "That folder is inside your library. Choose one outside it."}
        if move and (clashes := lib.clashes(old, new)):
            return {"why": f"That folder already has {', '.join(clashes[:3])}{'…' if len(clashes) > 3 else ''}. Choose "
                           "another, or merge the two in Finder."}
        return None

    def close(self) -> None:
        self._closing.set()
        youtube.stop()
        self._stop_phone()
        if self._waiting:
            self._waiting[1].shutdown()
        for jobs in self._jobs.values():
            jobs.put(None)
        self._workers["serve"].join()  # it may be being put up
        if self._server:
            self._server.sing.stop()  # a take being sung is kept
            self._server.shutdown()
            self._server.server_close()
        if self._download:
            self._download.terminate()  # it goes on from there the next time
        self._stop.set()
        if self._recording:
            self._recording.join()  # the take is kept
        self.session.stop()  # a question left unanswered: the take waits to be filed
        if self._files and self._files.is_alive():
            while True:  # those not begun wait to be filed too
                try:
                    self.filer.takes.get_nowait()
                except queue.Empty:
                    break
            self.filer.takes.put(None)
            self.filer.join()
        for name, worker in self._workers.items():
            worker.join(5 if name == "online" else None)  # a download was stopped: at most a pause is waited for
        if self._scratch:
            shutil.rmtree(self._scratch, ignore_errors=True)


def main() -> None:
    # Only what say() writes goes to the app: anything a library prints goes to stderr instead.
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    writing = threading.Lock()

    def say(event: str, **fields) -> None:
        with writing:
            try:
                out.write(json.dumps({"event": event, **fields}) + "\n")
                out.flush()
            except (BrokenPipeError, ValueError):
                pass  # the app is gone: stdin closes too

    os.environ.setdefault("HF_HUB_OFFLINE", "1")  # as for cli.py
    app = App(say)
    app.open()
    for line in sys.stdin:
        try:
            asked = json.loads(line)
        except ValueError:
            continue
        if isinstance(asked, dict):
            app.do(asked)
    app.close()


if __name__ == "__main__":
    main()
