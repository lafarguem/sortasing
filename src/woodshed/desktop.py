"""What the desktop app (desktop/) runs: Woodshed, driven by JSON lines on stdin, answering with JSON lines on stdout.

It's told {"do": …}:
  hello                    say everything again (the window was reloaded)
  record / stop            record a take, then file it
  keep / discard  (take)   a take too short to be sure it's one
  answer  (take, answer)   which song a take is (see phone.Session.answer())
  file-waiting             file the takes waiting to be
  download                 the models, after "models"

It says {"event": …}:
  ready  (library, microphone)     it can record
  setup  (why)                     it can't, until what's wrong with the settings is put right
  models  (names, bytes)           it can't, until these are downloaded
  downloading  (done)              how much of them is, from 0 to 1; null if it stopped, and "error" says why
  recording / level (seconds, db) / recorded
  takes  (takes)                   those of this session (phone.Session; also "short": keep or discard it?)
  waiting  (count)                 takes recorded before, not filed
  step  (doing)                    what's going on, null when it's done
  note  (text) / error  (text)

It stops when stdin closes, so it never outlives the app for long: the take being filed is finished first, and the
others wait to be filed.
"""

import json
import os
import queue
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from woodshed import audio, config, filing, library as lib, microphones, models, phone
from woodshed.library import Library
from woodshed.listener import Listener

LEVELS_PER_SECOND = 20
DOWNLOAD_EVERY = 0.5  # seconds between two looks at how far the models' download is


def _suggested_microphone() -> str | None:
    """The one `shed init` would suggest; None for the system's default if there's none."""
    import sounddevice as sd

    names = [d["name"] for d in sd.query_devices() if d["max_input_channels"] > 0]
    if not names:
        return None
    default = sd.default.device[0]
    return microphones.suggest(names, microphones.connections(), None,
                               sd.query_devices(default)["name"] if default >= 0 else None)


class Session(phone.Session):
    """The takes recorded since the app opened: the window is sent them all whenever one changes."""

    waits = "It's kept, with the takes waiting to be filed"

    def __init__(self, say):
        super().__init__()
        self._say = say

    def add(self, raw: Path, started: datetime, seconds: float, status: str) -> str:
        take = super().add(raw, started, seconds, status)
        self.show()
        return take

    def update(self, take: str, **fields) -> None:
        super().update(take, **fields)
        self.show()

    def remove(self, take: str) -> None:
        with self._changed:
            self._takes.pop(take, None)
        self.show()

    def status(self, take) -> str | None:
        with self._changed:
            return self._takes[take]["status"] if take in self._takes else None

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

    def outdated_reference(self, song: str, reference: lib.Reference) -> None:
        self._say("note", text=f"The reference melody of “{song}” was analyzed by an older version of Woodshed, so it's "
                               "rated against its scale until you set it again.")


class App:
    def __init__(self, say):
        self.say, self.session = say, Session(say)
        self.songs: Library | None = None  # until it's set up
        self.filer: filing.Filer | None = None
        self.microphone: str | None = None
        self._recording: threading.Thread | None = None
        self._stop = threading.Event()
        self._why: dict | None = None  # why it can't record: what was said of it
        self._download: subprocess.Popen | None = None

    def open(self) -> None:
        try:
            if not config.exists():
                config.save(config.Config(device=_suggested_microphone()))
            settings = config.load()
        except config.Unreadable as e:
            return self._unready("setup", why=str(e))
        settings.genius_token = os.environ.get("GENIUS_ACCESS_TOKEN") or settings.genius_token
        if settings.take_format not in lib.FORMATS:
            return self._unready("setup", why=f"take_format in {config.PATH} must be {' or '.join(lib.FORMATS)}.")
        self.songs = Library(Path(os.environ.get("WOODSHED_DIR") or settings.library), settings.take_format)
        self.microphone = os.environ.get("WOODSHED_DEVICE") or settings.device
        self._lock = filing.recover(self.songs)
        self.filer = filing.Filer(self.songs, settings, self.session, os.environ.get("WOODSHED_LANGUAGE"),
                                  Window(self.say))
        self.hello()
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
        self._download = subprocess.Popen([sys.executable, "-m", "woodshed.models"], env=online,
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
            return self.say("error", text=f"The models couldn't be downloaded: {why}")
        self._why = None
        self.hello()
        self._check_models()

    def hello(self) -> None:
        if self._why:
            return self.say(**self._why)
        if self.songs is None:
            return
        self.say("ready", library=str(self.songs.root), microphone=self.microphone)
        self.session.show()
        self.count_waiting()
        if self._recording and self._recording.is_alive():
            self.say("recording")

    def count_waiting(self) -> None:
        """Takes waiting that this session doesn't show as being dealt with."""
        self.say("waiting", count=len(self._left()))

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
        elif self.songs is None or self._why:
            return
        elif what == "record":
            self.record()
        elif what == "answer":
            self.session.answer(take, asked.get("answer"))
        elif what in ("keep", "discard") and self.session.status(take) == "short":
            if what == "keep":
                self._file(self.songs.incoming / take)
            else:
                (self.songs.incoming / take).unlink(missing_ok=True)
                self.session.remove(take)
        elif what == "file-waiting":
            for path, recorded, _ in self._left():
                try:
                    seconds = len(audio.load(path)) / audio.SAMPLE_RATE
                except audio.AudioError as e:
                    self.say("error", text=f"Can't read {path.name}: {e}")
                    continue
                self.session.add(path, recorded, seconds, "waiting")
                self.filer.takes.put(path)
            self.count_waiting()

    def record(self) -> None:
        if self._recording and self._recording.is_alive():
            return
        self._stop.clear()
        self._recording = threading.Thread(target=self._record)
        self._recording.start()

    def _record(self) -> None:
        import sounddevice as sd

        from woodshed import recorder

        started = datetime.now()
        raw = self.songs.raw_path(started)
        recording = raw.with_suffix(".recording")  # not waiting to be filed until it's finished
        device, last, peak = self.microphone, 0.0, -120.0

        def heard(seconds: float, db: float) -> None:
            nonlocal last, peak
            peak = max(peak, float(db))
            if seconds - last >= 1 / LEVELS_PER_SECOND:
                self.say("level", seconds=round(seconds, 2), db=round(peak, 1))
                last, peak = seconds, -120.0

        self.say("recording")
        try:
            recorder.capture(recording, int(device) if device and device.isdigit() else device, 1, self._stop.is_set,
                             heard)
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

    def _sort(self, raw: Path, started: datetime) -> None:
        """Files a take just recorded, unless it's silent; if it's short, that's asked first."""
        samples = audio.load(raw)
        if filing.silent(samples):
            raw.unlink()
            self.say("error", text="The recording is completely silent, so it wasn't kept. Allow Woodshed to use the "
                                   "microphone in System Settings → Privacy & Security → Microphone.")
            return
        playing = filing.playing_seconds(samples, *audio.playing_bounds(samples))
        short = playing < filing.MIN_TAKE_SECONDS
        self.session.add(raw, started, playing, "short" if short else "waiting")
        if not short:
            self.filer.takes.put(raw)

    def _file(self, raw: Path) -> None:
        self.session.update(raw.name, status="waiting")
        self.filer.takes.put(raw)

    def close(self) -> None:
        if self._download:
            self._download.terminate()  # it goes on from there the next time
        self._stop.set()
        if self._recording:
            self._recording.join()  # the take is kept
        self.session.stop()  # a question left unanswered: the take waits to be filed
        if self.filer and self.filer.is_alive():
            while True:  # those not begun wait to be filed too
                try:
                    self.filer.takes.get_nowait()
                except queue.Empty:
                    break
            self.filer.takes.put(None)
            self.filer.join()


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
