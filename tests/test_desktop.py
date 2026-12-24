"""The desktop app's side of Woodshed (desktop.py), driven as the app drives it."""

import json
import shutil
import subprocess
import sys
import time

import pytest
from conftest import SONGS, add_take, mishear, recording

from woodshed import config, desktop, filing, models, recorder


class Window:
    def __init__(self):
        self.said = []

    def __call__(self, event, **fields):
        self.said.append(json.loads(json.dumps({"event": event, **fields})))

    def last(self, event):
        return next((s for s in reversed(self.said) if s["event"] == event), None)

    def wait(self, true, seconds=10):
        until = time.monotonic() + seconds
        while not true():
            assert time.monotonic() < until, self.said[-5:]
            time.sleep(0.01)

    def status(self):
        takes = (self.last("takes") or {}).get("takes")
        return takes[-1]["status"] if takes else None


@pytest.fixture
def app(shed, tmp_path, monkeypatch):
    window = Window()
    app = desktop.App(window)
    app.window, app.mic = window, recording(tmp_path, "mic.wav")

    def capture(dest, device, channels, stopped, heard):
        shutil.copy(app.mic, dest)
        heard(0.1, -20.0)
        while not stopped():
            time.sleep(0.005)

    monkeypatch.setattr(recorder, "capture", capture)
    app.open()
    yield app
    app.close()


def record(app):
    app.do({"do": "record"})
    app.window.wait(lambda: app.window.last("level"))
    app.do({"do": "stop"})
    app._recording.join()


def test_a_take_is_recorded_named_and_rated(app, shed, rng):
    shed.heard = mishear(SONGS["Harbor Lights"], 0.2, rng)
    record(app)
    app.window.wait(lambda: app.window.status() == "question")
    take = app.window.last("takes")["takes"][0]
    app.do({"do": "answer", "take": take["id"], "answer": {"name": "Harbor Lights"}})
    app.window.wait(lambda: app.window.status() == "filed")
    result = app.window.last("takes")["takes"][0]["result"]
    assert result["song"] == "Harbor Lights" and result["rating"].startswith("Rated ")
    assert [len(takes) for takes in shed.library.songs().values()] == [1]
    assert not shed.library.waiting()

    time.sleep(1.1)  # takes are named by the second they start
    record(app)  # the next one is recognized
    app.window.wait(lambda: [t["status"] for t in app.window.last("takes")["takes"]] == ["filed", "filed"])


def test_a_short_take_is_kept_or_not_as_you_say(app, shed, tmp_path):
    app.mic = recording(tmp_path, "short.wav", seconds=5)
    record(app)
    assert app.window.status() == "short"
    app.do({"do": "discard", "take": app.window.last("takes")["takes"][0]["id"]})
    assert app.window.last("takes")["takes"] == [] and not shed.library.waiting()

    record(app)
    app.do({"do": "keep", "take": app.window.last("takes")["takes"][0]["id"]})
    app.window.wait(lambda: app.window.status() == "question")


def test_a_silent_take_says_to_allow_the_microphone(app, shed, tmp_path):
    app.mic = tmp_path / "silence.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=3", str(app.mic)], check=True)
    record(app)
    assert "Privacy & Security" in app.window.last("error")["text"] and not shed.library.waiting()


def test_closing_leaves_an_unnamed_take_waiting_and_the_next_time_files_it(app, shed):
    record(app)
    app.window.wait(lambda: app.window.status() == "question")
    app.close()
    assert len(shed.library.waiting()) == 1
    app._lock.close()

    again = desktop.App(window := Window())
    again.open()
    assert window.last("waiting")["count"] == 1
    again.do({"do": "file-waiting"})
    window.wait(lambda: window.status() == "question")
    assert window.last("waiting")["count"] == 0
    again.close()


def test_closing_while_recording_keeps_the_take(app, shed):
    app.do({"do": "record"})
    app.window.wait(lambda: app.window.last("level"))
    app.close()
    assert len(shed.library.waiting()) + len(shed.library.unsorted()) == 1


def test_a_take_being_filed_elsewhere_is_left_alone(shed):
    stuck = shed.library.incoming / "2026-09-22_18-30-00.wav.filing"
    stuck.touch()
    lock = filing.recover(shed.library)
    assert [p.name for p in shed.library.waiting()] == ["2026-09-22_18-30-00.wav"]
    shed.library.waiting()[0].rename(stuck)
    assert filing.recover(shed.library) is None and stuck.exists()
    lock.close()


def test_what_is_missing_is_said(shed, monkeypatch):
    monkeypatch.setattr(models, "missing", lambda: ["Whisper"])
    app = desktop.App(window := Window())
    app.open()
    window.wait(lambda: window.last("models"))
    assert window.last("models")["names"] == ["Whisper"]
    app.do({"do": "record"})
    assert not window.last("recording")

    config.PATH.write_text("nonsense")
    app = desktop.App(window := Window())
    app.open()
    assert "Can't read" in window.last("setup")["why"]


def test_the_models_are_downloaded_when_asked_then_it_can_record(shed, monkeypatch):
    missing, runs = [models.RMVPE], []

    class Download(subprocess.Popen):
        def __init__(self, command, env, **how):
            runs.append((command[1:], "HF_HUB_OFFLINE" in env))
            fails = len(runs) == 1
            if not fails:
                missing.clear()
            super().__init__([sys.executable, "-c", "import sys; sys.exit('no network')" if fails else ""], env=env, **how)

    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setattr(models, "missing", lambda: list(missing))
    monkeypatch.setattr(models, "downloaded_bytes", lambda: 0)
    monkeypatch.setattr(desktop, "DOWNLOAD_EVERY", 0.01)
    monkeypatch.setattr(desktop.subprocess, "Popen", Download)
    app = desktop.App(window := Window())
    app.open()
    window.wait(lambda: window.last("models"))
    assert window.last("models")["bytes"] == models.SIZES[models.RMVPE]
    app.do({"do": "download"})
    window.wait(lambda: window.last("error"))
    assert "no network" in window.last("error")["text"] and window.last("downloading")["done"] is None
    app.do({"do": "download"})
    window.wait(lambda: app.filer.is_alive())
    assert runs == [(["-m", "woodshed.models"], False)] * 2
    assert [s["event"] for s in window.said if s["event"] in ("ready", "error")] == ["ready", "error", "ready"]
    app.close()


def test_the_first_time_it_picks_a_microphone(shed, monkeypatch):
    import sounddevice as sd

    devices = [{"name": "Earbuds", "max_input_channels": 1}, {"name": "MacBook Pro Microphone", "max_input_channels": 1}]
    monkeypatch.setattr(sd, "query_devices", lambda device=None: devices if device is None else devices[device])
    monkeypatch.setattr(sd.default, "device", [0, 1])
    monkeypatch.setattr(desktop.microphones, "connections", lambda: {
        "Earbuds": "coreaudio_device_type_bluetooth", "MacBook Pro Microphone": "coreaudio_device_type_builtin"})
    monkeypatch.setenv("WOODSHED_DIR", str(shed.library.root))
    config.PATH.unlink()
    app = desktop.App(window := Window())
    app.open()
    assert window.last("ready")["microphone"] == "MacBook Pro Microphone" == config.load().device
    app.close()


def test_it_talks_in_json_lines_and_stops_with_the_app(tmp_path):
    (tmp_path / "woodshed").mkdir()
    (tmp_path / "woodshed" / "config.toml").write_text("nonsense")
    done = subprocess.run([sys.executable, "-m", "woodshed.desktop"], input='nonsense\n[]\n{"do": "hello"}\n', text=True,
                          capture_output=True, timeout=30, env={"XDG_CONFIG_HOME": str(tmp_path), "PATH": "/usr/bin"})
    assert done.returncode == 0
    assert [json.loads(line)["event"] for line in done.stdout.splitlines()] == ["setup", "setup"]


def test_a_song_is_shown_at_once_then_again_as_its_takes_get_rated(app, shed, tone):
    from datetime import datetime

    for day in (1, 2):
        add_take(shed.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, day, 20, 0), [])
    app.do({"do": "songs"})
    app.window.wait(lambda: app.window.last("songs"))
    assert app.window.last("songs")["songs"] == [
        {"title": "Harbor Lights", "takes": 2, "latest": "2026-06-02 20:00", "reference": False}]
    app.do({"do": "song", "title": "Harbor Lights"})
    app.window.wait(lambda: (app.window.last("song") or {}).get("unrated") == 0)
    assert [s["unrated"] for s in app.window.said if s["event"] == "song"] == [2, 1, 0]
    first, last = app.window.last("song")["takes"]
    assert (first["number"], last["number"]) == (1, 2) and last["rating"].startswith("Rated ")
    assert 0 <= last["overall"] <= 10 and last["path"].endswith("2026-06-02_20-00.mp3")
    app.do({"do": "song", "title": "Nothing"})  # gone meanwhile: the list again
    app.window.wait(lambda: app.window.said[-1]["event"] == "songs")


def test_the_phones_page_is_served_to_the_app_alone(app):
    import urllib.request

    app.do({"do": "page", "tab": "tune"})
    app.window.wait(lambda: app.window.last("page"))
    url = app.window.last("page")["url"]
    assert url.startswith("http://127.0.0.1:") and app._pages.server_address[0] == "127.0.0.1"
    assert b"tab-tune" in urllib.request.urlopen(url).read()
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(url.split("?")[0])


def saved(app, **settings):
    move = settings.pop("move", None)
    before = len(app.window.said)
    app.do({"do": "save", "settings": settings, "move": move})
    app.window.wait(lambda: any(s["event"] in ("saved", "unsaved", "restart") for s in app.window.said[before:]))
    return next(s for s in app.window.said[before:] if s["event"] in ("saved", "unsaved", "restart"))


def test_settings_are_shown_checked_and_saved(app, shed, monkeypatch):
    import sounddevice as sd

    from woodshed import genius

    monkeypatch.setattr(sd, "query_devices", lambda device=None: [{"name": "Mic", "max_input_channels": 1}])
    monkeypatch.setattr(desktop.microphones, "connections", lambda: {})
    app.settings.genius_token = "secret"
    config.save(app.settings)
    app.do({"do": "settings"})
    app.window.wait(lambda: app.window.last("settings"))
    assert app.window.last("settings")["settings"]["genius_token"] is True
    assert "secret" not in json.dumps(app.window.said)

    assert saved(app, take_format="m4a", device="Mic")["event"] == "saved"
    assert config.load().take_format == "m4a" and config.load().genius_token == "secret"
    assert app.songs.suffix == ".m4a" and app.microphone == "Mic"
    assert "10/10" in saved(app, pitch_best_cents=50)["why"] and "number" in saved(app, pitch_best_cents="x")["why"]

    def reject(query, token):
        raise genius.InvalidToken("no")

    monkeypatch.setattr(genius, "search", reject)
    assert "rejected" in saved(app, genius_token="wrong")["why"] and config.load().genius_token == "secret"


def test_the_library_moves_to_another_folder_if_you_say_so(app, shed, tone, tmp_path):
    from datetime import datetime

    add_take(shed.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, 1, 20, 0), [])
    new = tmp_path / "elsewhere"
    assert saved(app, library=str(new))["moves"] and not new.exists()
    assert "inside" in saved(app, library=str(shed.library.root / "in"), move=True)["why"]
    assert saved(app, library=str(new), move=True)["event"] == "restart"
    assert (new / "Harbor Lights" / "2026-06-01_20-00.mp3").exists() and not shed.library.root.exists()
    assert config.load().library == str(new)


def test_the_window_goes_on_while_a_take_is_rated(app, shed, tone, monkeypatch):
    import threading
    from datetime import datetime

    add_take(shed.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, 1, 20, 0), [])
    rating, go_on, rate = threading.Event(), threading.Event(), desktop.feedback.rate

    def slow(*args, **kwargs):
        rating.set()
        assert go_on.wait(10)
        return rate(*args, **kwargs)

    monkeypatch.setattr(desktop.feedback, "rate", slow)
    app.do({"do": "song", "title": "Harbor Lights"})
    assert rating.wait(10)
    try:
        app.do({"do": "songs"})
        app.window.wait(lambda: app.window.last("songs"))
    finally:
        go_on.set()
    app.window.wait(lambda: app.window.last("song")["unrated"] == 0)


def test_a_token_from_the_environment_isnt_written_down(app, monkeypatch):
    monkeypatch.setenv("GENIUS_ACCESS_TOKEN", "from-outside")
    app.settings.genius_token = "from-outside"
    assert saved(app, take_format="m4a")["event"] == "saved"
    assert config.load().genius_token != "from-outside" and app.settings.genius_token == "from-outside"


def test_a_move_that_fails_keeps_the_library_where_it_was(app, shed, tone, tmp_path, monkeypatch):
    from datetime import datetime

    add_take(shed.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, 1, 20, 0), [])

    def fail(old, new):
        raise OSError("disk full")

    monkeypatch.setattr(desktop.lib, "move", fail)
    before = config.load().library
    assert "disk full" in saved(app, library=str(tmp_path / "elsewhere"), move=True)["why"]
    assert config.load().library == before
    app.do({"do": "songs"})  # and the window goes on
    app.window.wait(lambda: app.window.last("songs"))
