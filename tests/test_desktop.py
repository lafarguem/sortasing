"""The desktop app's side of Zong (desktop.py), driven as the app drives it."""

import json
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
from conftest import SONGS, add_take, hearing, mishear, recording
from test_melody import LINES, sing

from zong import along, audio, config, desktop, filing, isolate, library, models, originals, recorder, rmvpe, shelf, songsterr, youtube
from zong.library import Note
from zong.listener import Listener
from zong.rating import Metrics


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
def app(zong, tmp_path, monkeypatch):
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
    if app._library:  # what's sent ahead of the views being opened isn't what the tests ask for
        window.wait(lambda: len([s for s in window.said if s["event"] == "songs"]) == 2)
        window.said[:] = [s for s in window.said if s["event"] not in ("settings", "songs", "phone")]
    yield app
    app.close()


def record(app):
    app.do({"do": "record"})
    app.window.wait(lambda: app.window.last("level"))
    app.do({"do": "stop"})
    app._recording.join()


def test_a_take_is_recorded_named_and_rated(app, zong, rng):
    zong.heard = mishear(SONGS["Harbor Lights"], 0.2, rng)
    record(app)
    app.window.wait(lambda: app.window.status() == "question")
    take = app.window.last("takes")["takes"][0]
    shares = [said["share"] for said in app.window.said if said["event"] == "progress" and said["take"] == take["id"]]
    assert shares == sorted(shares) and len(shares) >= 4 and shares[-1] == 1  # separated, transcribed, rated…
    assert "progress" not in take  # it's asked: nothing goes on
    app.do({"do": "answer", "take": take["id"], "answer": {"name": "Harbor Lights"}})
    app.window.wait(lambda: app.window.status() == "filed")
    result = app.window.last("takes")["takes"][0]["result"]
    assert result["song"] == "Harbor Lights" and result["rating"].startswith("Rated ")
    assert [len(takes) for takes in zong.library.songs().values()] == [1]
    assert not zong.library.waiting()

    time.sleep(1.1)  # takes are named by the second they start
    record(app)  # the next one is recognized
    app.window.wait(lambda: [t["status"] for t in app.window.last("takes")["takes"]] == ["filed", "filed"])


def test_a_short_take_is_kept_or_not_as_you_say(app, zong, tmp_path):
    app.mic = recording(tmp_path, "short.wav", seconds=5)
    record(app)
    assert app.window.status() == "short"
    app.do({"do": "discard", "take": app.window.last("takes")["takes"][0]["id"]})
    app.window.wait(lambda: app.window.last("takes")["takes"] == [])
    assert not zong.library.waiting() and app.window.last("done")["text"] == "Take deleted."

    record(app)
    app.do({"do": "keep", "take": app.window.last("takes")["takes"][0]["id"]})
    app.window.wait(lambda: app.window.status() == "question")


def test_a_take_is_deleted_while_its_being_filed(app, zong, trashed, monkeypatch):
    separating, go = threading.Event(), threading.Event()
    separate = isolate.separate
    monkeypatch.setattr(isolate, "separate", lambda *a, **k: (separating.set(), go.wait(20), separate(*a, **k))[-1])
    record(app)
    assert separating.wait(20)
    app.do({"do": "discard", "take": app.window.last("takes")["takes"][0]["id"]})
    app.window.wait(lambda: app.window.last("takes")["takes"] == [])  # at once, for you
    assert app.window.last("done")["text"] == "Take deleted."
    go.set()
    app.window.wait(lambda: len(list(trashed.iterdir())) == 1)
    assert zong.library.songs() == {} and not zong.library.waiting()


def test_a_silent_take_says_to_allow_the_microphone(app, zong, tmp_path):
    app.mic = tmp_path / "silence.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=3", str(app.mic)], check=True)
    record(app)
    assert "Privacy & Security" in app.window.last("error")["text"] and not zong.library.waiting()


def test_closing_leaves_an_unnamed_take_waiting_and_the_next_time_files_it(app, zong):
    record(app)
    app.window.wait(lambda: app.window.status() == "question")
    app.close()
    assert len(zong.library.waiting()) == 1
    app._lock.close()

    again = desktop.App(window := Window())
    again.open()
    assert window.last("waiting")["count"] == 1
    again.do({"do": "file-waiting"})
    window.wait(lambda: window.status() == "question")
    assert window.last("waiting")["count"] == 0
    again.close()


def test_takes_waiting_from_before_are_listed_and_each_is_filed_or_deleted(app, zong, tmp_path):
    app.close()
    app._lock.close()
    for name in ("2026-09-22_18-30-00.wav", "2026-09-22_18-40-00.wav"):
        shutil.copy(recording(tmp_path, name), zong.library.incoming / name)

    again = desktop.App(window := Window())
    again.open()
    listed = window.last("takes")["takes"]
    assert [(take["id"][:19], take["status"]) for take in listed] == [("2026-09-22_18-30-00", "kept"), ("2026-09-22_18-40-00", "kept")]
    assert all(take["seconds"] > 1 for take in listed) and window.last("waiting")["count"] == 2

    again.do({"do": "discard", "take": listed[0]["id"]})
    window.wait(lambda: window.last("waiting")["count"] == 1)
    assert [path.name for path in zong.library.waiting()] == [listed[1]["id"]]
    assert [take["id"] for take in window.last("takes")["takes"]] == [listed[1]["id"]]

    again.do({"do": "keep", "take": listed[1]["id"]})
    assert window.last("waiting")["count"] == 0
    window.wait(lambda: window.status() == "question")
    again.close()


def test_no_two_scripts_of_the_window_give_the_same_name_to_different_things():
    ui = Path(__file__).parent.parent / "desktop" / "ui"  # they share one scope: the last would silently replace the others
    named = Counter(name for script in [*ui.glob("*.js"), *(ui.parent.parent / "src/zong/shared").glob("*.js")]
                    for name in re.findall(r"^(?:async )?(?:function|const|let|class) (\w+)", script.read_text(), re.MULTILINE))
    assert [name for name, times in named.items() if times > 1] == []


def test_closing_while_recording_keeps_the_take(app, zong):
    app.do({"do": "record"})
    app.window.wait(lambda: app.window.last("level"))
    app.close()
    assert len(zong.library.waiting()) + len(zong.library.unsorted()) == 1


def test_a_take_being_filed_elsewhere_is_left_alone(zong):
    stuck = zong.library.incoming / "2026-09-22_18-30-00.wav.filing"
    stuck.touch()
    lock = filing.recover(zong.library)
    assert [p.name for p in zong.library.waiting()] == ["2026-09-22_18-30-00.wav"]
    zong.library.waiting()[0].rename(stuck)
    assert filing.recover(zong.library) is None and stuck.exists()
    lock.close()


def test_what_is_missing_is_said(zong, monkeypatch):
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


def test_the_models_are_downloaded_when_asked_then_it_can_record(zong, monkeypatch):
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
    assert runs == [(["-m", "zong.models"], False)] * 2
    assert [s["event"] for s in window.said if s["event"] in ("ready", "error")] == ["ready", "error", "ready"]
    app.close()


def test_the_first_time_it_picks_a_microphone(zong, monkeypatch):
    import sounddevice as sd

    devices = [{"name": "Earbuds", "max_input_channels": 1}, {"name": "MacBook Pro Microphone", "max_input_channels": 1}]
    monkeypatch.setattr(sd, "query_devices", lambda device=None: devices if device is None else devices[device])
    monkeypatch.setattr(sd.default, "device", [0, 1])
    monkeypatch.setattr(desktop.microphones, "connections", lambda: {
        "Earbuds": "coreaudio_device_type_bluetooth", "MacBook Pro Microphone": "coreaudio_device_type_builtin"})
    monkeypatch.setenv("ZONG_DIR", str(zong.library.root))
    config.PATH.unlink()
    app = desktop.App(window := Window())
    app.open()
    assert window.last("ready")["microphone"] == "MacBook Pro Microphone" == config.load().device
    app.close()


def test_a_microphone_is_picked_and_the_usual_one_stands_in_for_it(app, monkeypatch):
    import sounddevice as sd

    connected = [{"name": "MacBook Pro Microphone", "max_input_channels": 1}, {"name": "Scarlett Solo USB", "max_input_channels": 2}]
    monkeypatch.setattr(sd, "query_devices", lambda device=None: connected if device is None else connected[device])
    monkeypatch.setattr(sd.default, "device", [0, 1])
    monkeypatch.setattr(sd, "_terminate", lambda: None)
    monkeypatch.setattr(sd, "_initialize", lambda: None)
    monkeypatch.setattr(desktop.microphones, "connections", lambda: {"Scarlett Solo USB": "coreaudio_device_type_usb"})
    used, capture = [], recorder.capture
    monkeypatch.setattr(recorder, "capture", lambda dest, device, *rest: (used.append(device), capture(dest, device, *rest)))

    app.do({"do": "microphone", "name": "Scarlett Solo USB"})
    app.do({"do": "microphones"})
    app.window.wait(lambda: app.window.last("microphones"))
    assert config.load().device == "Scarlett Solo USB"
    said = app.window.last("microphones")
    assert said["chosen"] == "Scarlett Solo USB" and said["usual"] == "MacBook Pro Microphone"
    assert [m["note"] for m in said["microphones"]] == ["", "USB audio interface"]

    record(app)
    unplugged = connected.pop()
    app.window.said.clear()
    record(app)
    assert "isn't connected" in app.window.last("note")["text"]
    connected.append(unplugged)
    app.window.said.clear()
    record(app)
    assert used == ["Scarlett Solo USB", None, "Scarlett Solo USB"] and not app.window.last("note")


def test_it_talks_in_json_lines_and_stops_with_the_app(tmp_path):
    (tmp_path / "zong").mkdir()
    (tmp_path / "zong" / "config.toml").write_text("nonsense")
    done = subprocess.run([sys.executable, "-m", "zong.desktop"], input='nonsense\n[]\n{"do": "hello"}\n', text=True,
                          capture_output=True, timeout=30, env={"XDG_CONFIG_HOME": str(tmp_path), "PATH": "/usr/bin"})
    assert done.returncode == 0
    assert [json.loads(line)["event"] for line in done.stdout.splitlines()] == ["setup", "setup"]


def test_a_song_is_shown_at_once_then_again_as_its_takes_get_rated(app, zong, tone):
    from datetime import datetime

    for day in (1, 2):
        add_take(zong.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, day, 20, 0), [])
    app.do({"do": "songs"})
    app.window.wait(lambda: app.window.last("songs"))
    assert app.window.last("songs")["songs"] == [
        {"title": "Harbor Lights", "takes": 2, "latest": "2026-06-02 20:00", "rating": None, "original": False, "sung": False}]
    app.do({"do": "song", "title": "Harbor Lights"})
    app.window.wait(lambda: (app.window.last("song") or {}).get("unrated") == 0)
    assert [s["unrated"] for s in app.window.said if s["event"] == "song"] == [2, 1, 0]
    first, last = app.window.last("song")["takes"]
    assert (first["number"], last["number"]) == (1, 2) and last["rating"].startswith("Rated ")
    assert 0 <= last["overall"] <= 10 and last["path"].endswith("2026-06-02_20-00.mp3")
    app.do({"do": "songs"})  # with how the latest take rated, now that it has been
    app.window.wait(lambda: app.window.last("songs")["songs"][0]["rating"] == last["overall"])
    app.do({"do": "song", "title": "Nothing"})  # gone meanwhile: the list again
    app.window.wait(lambda: app.window.said[-1]["event"] == "songs")


def test_what_the_views_show_is_there_before_they_are_opened(zong, tone, monkeypatch):
    from datetime import datetime

    from zong import shelf

    path = add_take(zong.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, 1, 20, 0), LINES, metrics=Metrics(20, 0.02))
    window = Window()
    app = desktop.App(window)
    app.open()
    try:
        window.wait(lambda: window.last("settings") and window.last("phone") and window.last("songs")
                    and window.last("songs")["songs"][0]["rating"] is not None)
        assert window.last("songs")["songs"][0]["title"] == "Harbor Lights" and path in shelf._rated
        first = next(s for s in window.said if s["event"] == "songs")
        assert first["songs"][0]["title"] == "Harbor Lights"  # without waiting for its rating
    finally:
        app.close()


def test_a_songs_takes_are_compared_once_until_one_or_its_original_changes(harbor, zong, monkeypatch):
    from zong import melody, shelf
    from zong.listener import Listener

    library, compared, compare = zong.library, [], melody.compare
    monkeypatch.setattr(melody, "compare", lambda *asked: compared.append(1) or compare(*asked))

    def shown():
        compared.clear()
        song = shelf.song(library, "Harbor Lights", config.Config().marks(), Listener())
        return song["takes"][0], len(compared)

    path = library.songs()["Harbor Lights"][0]
    library.save_melody(path, sing(off=0.2))
    before, times = shown()
    assert times == 0  # no original
    library.set_original("Harbor Lights", sing(), "original.mp3")
    against, times = shown()
    assert times == 1 and against["pitch"] != before["pitch"]
    assert shown() == (against, 0)
    library.save_melody(path, sing(off=0.4))
    flatter, times = shown()
    assert times == 1 and flatter["pitch"] < against["pitch"]
    library.remove_original("Harbor Lights")
    assert shown() == (before, 0)


def test_the_window_is_told_where_to_ask_and_answered_alone(app):
    import urllib.request

    app.window.wait(lambda: app.window.last("server"))
    where = app.window.last("server")
    assert where["url"].startswith("http://127.0.0.1:") and app._server.server_address[0] == "127.0.0.1"

    def ask(key, method="GET"):
        return urllib.request.urlopen(urllib.request.Request(where["url"] + "tune", headers={"X-Zong-Key": key} if key else {}, method=method))
    answer = ask(where["key"])
    assert json.load(answer)["tunings"] and answer.headers["Access-Control-Allow-Origin"] == "tauri://localhost"
    asked_first = ask(None, "OPTIONS")  # a browser does, for a page that's from elsewhere
    assert asked_first.status == 204 and "X-Zong-Key" in asked_first.headers["Access-Control-Allow-Headers"]
    with pytest.raises(urllib.error.HTTPError):
        ask("guess")
    app.window.said.clear()
    app.do({"do": "hello"})  # the window was reloaded
    assert app.window.last("server") == where


def saved(app, **settings):
    move = settings.pop("move", None)
    before = len(app.window.said)
    app.do({"do": "save", "settings": settings, "move": move})
    app.window.wait(lambda: any(s["event"] in ("saved", "unsaved", "restart") for s in app.window.said[before:]))
    return next(s for s in app.window.said[before:] if s["event"] in ("saved", "unsaved", "restart"))


def test_settings_are_shown_checked_and_saved(app, zong, monkeypatch):
    import sounddevice as sd

    from zong import genius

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


def test_the_library_moves_to_another_folder_if_you_say_so(app, zong, tone, tmp_path):
    from datetime import datetime

    add_take(zong.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, 1, 20, 0), [])
    new = tmp_path / "elsewhere"
    assert saved(app, library=str(new))["moves"] and not new.exists()
    assert "inside" in saved(app, library=str(zong.library.root / "in"), move=True)["why"]
    assert saved(app, library=str(new), move=True)["event"] == "restart"
    assert (new / "Harbor Lights" / "2026-06-01_20-00.mp3").exists() and not zong.library.root.exists()
    assert config.load().library == str(new)


def test_the_window_goes_on_while_a_take_is_rated(app, zong, tone, monkeypatch):
    import threading
    from datetime import datetime

    add_take(zong.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, 1, 20, 0), [])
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


def test_a_move_that_fails_keeps_the_library_where_it_was(app, zong, tone, tmp_path, monkeypatch):
    from datetime import datetime

    add_take(zong.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, 1, 20, 0), [])

    def fail(old, new):
        raise OSError("disk full")

    monkeypatch.setattr(desktop.lib, "move", fail)
    before = config.load().library
    assert "disk full" in saved(app, library=str(tmp_path / "elsewhere"), move=True)["why"]
    assert config.load().library == before
    app.do({"do": "songs"})  # and the window goes on
    app.window.wait(lambda: app.window.last("songs"))


VIDEO = youtube.Video("https://www.youtube.com/watch?v=a1", "Harbor Lights (Official Audio)", "The Originals", 201, "1994")


@pytest.fixture
def harbor(app, zong, tone):
    from datetime import datetime

    add_take(zong.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, 1, 20, 0), LINES, metrics=Metrics(20, 0.02))
    zong.melody = sing()
    return app


def referring(app, **asked):
    """What setting the original last said, once it's over."""
    before = len(app.window.said)
    app.do({"title": "Harbor Lights", **asked})

    def over():
        return next((s for s in app.window.said[before:] if s["event"] == "original" and "doing" not in s), None)
    app.window.wait(over)
    return over()


def test_an_original_is_found_on_youtube_set_and_removed(harbor, zong, monkeypatch):
    searched, folders = [], []

    def download(url, folder):
        folders.append(folder)
        return shutil.copy(harbor.mic, folder / "original.wav") and folder / "original.wav", VIDEO.title

    monkeypatch.setattr(youtube, "search", lambda query, results=5: searched.append(query) or [VIDEO])
    monkeypatch.setattr(youtube, "download", download)
    harbor.do({"do": "search", "title": "Harbor Lights", "artist": "The Originals"})
    harbor.window.wait(lambda: harbor.window.last("videos"))
    found = harbor.window.last("videos")
    assert searched == ["The Originals Harbor Lights official audio"] and found["videos"] == [
        {"link": VIDEO.url, "title": VIDEO.title, "channel": "The Originals", "about": "1994", "length": "3:21"}]

    harbor.do({"do": "song", "title": "Harbor Lights"})
    said = referring(harbor, do="original", link=VIDEO.url, artist="The Originals")

    assert said["said"].startswith("Rated against the melody of Harbor Lights (Official Audio) from now on (6 lines")
    assert zong.library.original("Harbor Lights").file == VIDEO.url and not folders[0].exists()
    assert zong.library.artist("Harbor Lights") == "The Originals"
    harbor.window.wait(lambda: (harbor.window.last("song") or {}).get("original")
                       and harbor.window.last("song")["unrated"] == 0)  # its take's melody is followed by itself
    assert harbor.window.last("song")["original"]["again"] == {"link": VIDEO.url}
    referring(harbor, do="remove-original")
    assert not zong.library.has_original("Harbor Lights")


def test_a_recording_that_sounds_like_another_song_is_asked_about(harbor, zong):
    zong.melody = sing(song=["completely other words are sung here all along"] * 6, tune=[[0] * 8] * 6)
    assert referring(harbor, do="original", file=str(harbor.mic))["unlike"] == ""
    assert not zong.library.has_original("Harbor Lights")
    assert "said" in referring(harbor, do="keep-original")
    assert zong.library.has_original("Harbor Lights")


def test_why_an_original_isnt_set_is_said(harbor, zong, tmp_path, monkeypatch):
    assert "isn't a link" in referring(harbor, do="original", link="--exec=rm")["why"]
    (tmp_path / "notes.mp3").write_text("not audio")
    assert "can't be used" in referring(harbor, do="original", file=str(tmp_path / "notes.mp3"))["why"]
    zong.melody = sing(order=[0, 1])
    assert "Only 14 words" in referring(harbor, do="original", file=str(harbor.mic))["why"]
    assert "original first" in referring(harbor, do="tab")["why"]
    zong.melody = sing()
    referring(harbor, do="original", file=str(harbor.mic))
    assert "Songsterr couldn't be reached" in referring(harbor, do="tab")["why"]
    monkeypatch.setattr(youtube, "search", lambda query: (_ for _ in ()).throw(youtube.YouTubeError("no network")))
    assert "no network" in referring(harbor, do="search")["why"]


def added(app, *paths):
    before = len(app.window.said)
    app.do({"do": "add", "paths": [str(path) for path in paths]})
    app.window.wait(lambda: any(s["event"] == "note" for s in app.window.said[before:]))
    return next(s for s in app.window.said[before:] if s["event"] == "note")["text"]


def test_recordings_are_added_and_those_unclear_asked_about_last(app, zong, tmp_path, rng):
    memos = tmp_path / "memos"
    memos.mkdir()
    memo, other = recording(memos, "a.m4a"), recording(memos, "b.mp3")
    zong.heard = mishear(SONGS["Harbor Lights"], 0.2, rng)
    assert added(app, memos) == "2 recordings to file."
    # The first is asked about at once if the second is slow to come: that one then waits.
    app.window.wait(lambda: sorted(t["status"] for t in app.window.last("takes")["takes"]) in (
        ["question", "unsure"], ["question", "waiting"]))
    first = next(t for t in app.window.last("takes")["takes"] if t["status"] == "question")
    assert first["optional"] and first["name"] in ("a.m4a", "b.mp3")
    app.do({"do": "answer", "take": first["id"], "answer": {"name": "Harbor Lights"}})
    # The other one is of the same song: that's clear now.
    app.window.wait(lambda: [t["status"] for t in app.window.last("takes")["takes"]] == ["filed", "filed"])
    assert len(zong.library.songs()["Harbor Lights"]) == 2 and memo.exists() and other.exists()
    assert added(app, memos) == "0 recordings to file (left out: 2 already filed)."


def test_a_recording_found_in_a_folder_can_be_skipped(app, zong, tmp_path):
    memos = tmp_path / "memos"
    memos.mkdir()
    recording(memos, "a.m4a")
    added(app, memos)
    app.window.wait(lambda: app.window.status() == "question")
    app.do({"do": "answer", "take": app.window.last("takes")["takes"][0]["id"], "answer": {"skip": True}})
    app.window.wait(lambda: app.window.status() == "skipped")
    assert not zong.library.songs() and list(zong.library.skipped().values()) == ["you skipped it"]
    assert "1 you skipped it" in added(app, memos)
    assert not [p for p in zong.library.root.rglob("*.m*") if p.is_file()]


@pytest.mark.parametrize("version, assets, told", [("0.14.0", ["Zong.dmg"], True), ("0.15.0", ["Zong.dmg"], False),
                                                   ("0.14.0", [], False), ("0.0.0", ["Zong.dmg"], False)])
def test_a_newer_version_is_told_of(app, monkeypatch, version, assets, told):
    import io

    monkeypatch.setenv("ZONG_APP_VERSION", version)
    release = {"tag_name": "v0.15.0", "assets": [{"name": name} for name in assets]}
    monkeypatch.setattr(desktop.urllib.request, "urlopen", lambda *args, **how: io.BytesIO(json.dumps(release).encode()))
    app._news()
    assert (app.window.last("update") == {"event": "update", "version": "0.15.0"}) == told


@pytest.fixture
def tabbed(harbor, zong, monkeypatch):
    """Harbor Lights with an original, and Songsterr's tab of it: two singers on the same notes, and a bass."""
    from test_songsterr import SENT, beat, heard, note, notes, read, track, voice_track

    tune = [57, 60, 62, 64, 60, 57, 55, 57]
    singer = track([[beat((1, 4), note(tune[(4 * bar + k) % 8], 1)) for k in range(4)] for bar in range(12)])
    bass = track([[beat((1, 2), note(45, 4)), beat((1, 2), note(45, 4))]] * 12)
    [voice] = read(singer)
    contour = heard([(a + 2.0, b + 2.0, p - 69) for a, b, p in notes(voice)], 28)
    follow = desktop.originals.follow
    monkeypatch.setattr(desktop.originals, "follow", lambda *args: (follow(*args)[0], contour, follow(*args)[2]))
    monkeypatch.setattr(songsterr, "find", lambda title, artist=None: [27])
    monkeypatch.setattr(songsterr, "fetch", lambda song_id: songsterr.song(SENT))
    monkeypatch.setattr(songsterr, "download", lambda tab: [
        (voice_track(n, name), {**written, "name": name})
        for n, (name, written) in enumerate([("Singer", singer), ("Singer 2", singer), ("Bass", bass)])])
    harbor.sent = SENT
    return harbor


def test_an_original_can_come_with_its_tab_and_another_of_its_tracks_be_picked(tabbed, zong):
    said = referring(tabbed, do="original", file=str(tabbed.mic), tab=True)["said"]
    assert "Rated against the melody" in said and "Singing along to “Harbor Lights” now follows" in said
    assert "--track" not in said
    assert zong.library.original("Harbor Lights").tab["tracks"] == ["Singer", "Singer 2", "Bass"]
    for name in ("Singer 2", "Singer"):  # its whole name, though the other's starts the same
        assert "said" in referring(tabbed, do="tab", track=name)
        assert zong.library.original("Harbor Lights").tab["track"] == name
    assert "No track of" in referring(tabbed, do="tab", track="Bass")["why"]
    assert zong.library.original("Harbor Lights").tab["track"] == "Singer"


def test_an_original_without_a_tab_on_songsterr_is_still_set(tabbed, zong, monkeypatch):
    monkeypatch.setattr(songsterr, "find", lambda title, artist=None: [])
    said = referring(tabbed, do="original", file=str(tabbed.mic), tab=True)["said"]
    assert said.endswith("No tab: Songsterr has no tab called “Harbor Lights”.")
    assert zong.library.has_original("Harbor Lights")


def test_the_bookmark_sends_a_tab(tabbed, zong, monkeypatch):
    import socket
    import urllib.request

    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    monkeypatch.setattr(songsterr, "PORT", port)
    monkeypatch.setattr(songsterr.Waiting, "LINGER", 0.1)
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    referring(tabbed, do="original", file=str(tabbed.mic))

    assert referring(tabbed, do="wait-tab")["waiting"] == ""
    tabbed.window.wait(lambda: opened)
    page = urllib.request.urlopen(opened[0]).read().decode()
    assert "Stop waiting in Zong" in page and "terminal" not in page.lower()
    assert referring(tabbed, do="stop-waiting")["said"] == ""
    with pytest.raises(OSError):
        urllib.request.urlopen(opened[0])

    referring(tabbed, do="wait-tab")

    def send(sent):
        request = urllib.request.Request(opened[0] + "tab", json.dumps(sent).encode(), {"Content-Type": "application/json"})
        return json.load(urllib.request.urlopen(request))

    assert send({"title": "junk"})["ok"] is False
    assert "Can't read it" in tabbed.window.last("original")["waiting"]
    assert send(tabbed.sent)["ok"] is True
    assert "now follows" in tabbed.window.last("original")["said"]
    assert zong.library.original("Harbor Lights").tab["file"] == tabbed.sent["url"]


def test_one_of_several_recordings_that_dont_match_is_got_again(harbor, zong, tone):
    from datetime import datetime

    add_take(zong.library, tone, "Gravel Road", 2, 7, datetime(2026, 6, 1, 20, 0), LINES)
    zong.melody = sing(song=["completely other words are sung here all along"] * 6, tune=[[0] * 8] * 6)
    for title in ("Harbor Lights", "Gravel Road"):
        assert "unlike" in referring(harbor, do="original", title=title, file=str(harbor.mic))
    for title in ("Harbor Lights", "Gravel Road"):  # only the last is still at hand
        assert "said" in referring(harbor, do="keep-original", title=title)
        assert zong.library.has_original(title)


def test_the_app_puts_up_the_page_for_the_phone(app, zong, tmp_path, rng, monkeypatch):
    import http.client
    import socket
    import ssl

    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        monkeypatch.setattr(desktop.phone, "PORT", free.getsockname()[1])
    monkeypatch.setattr(desktop.config, "PATH", tmp_path / "config" / "config.toml")
    config.save(app.settings)
    monkeypatch.setattr(desktop.phone, "addresses", lambda: ["127.0.0.1"])
    monkeypatch.setattr(desktop.phone, "name", lambda: "mac.local")

    def phone_said(**asked):
        before = len(app.window.said)
        app.do({"do": "phone", **asked})
        app.window.wait(lambda: any(s["event"] == "phone" for s in app.window.said[before:]))
        return app.window.last("phone")

    def ask(method, path, body=None, headers=None):
        connection = http.client.HTTPSConnection("127.0.0.1", desktop.phone.PORT, timeout=20,
                                                 context=ssl._create_unverified_context())
        connection.request(method, path, body=body, headers=headers or {})
        return connection.getresponse().read()

    assert phone_said()["on"] is False  # not until it's asked for
    said = phone_said(on=True)
    assert said["on"] and len(said["links"]) == 2 and "mac.local" in said["links"][1]
    assert len(said["code"]) == len(said["code"][0]) and set("".join(said["code"])) == {"0", "1"}
    assert config.load().phone
    key = said["links"][0].split("key=")[1]
    assert b'data-from="app"' in ask("GET", f"/?key={key}")

    zong.heard = mishear(SONGS["Harbor Lights"], 0.2, rng)
    ask("POST", "/takes", app.mic.read_bytes(), {"X-Zong-Key": key, "Content-Type": "audio/wav"})
    app.window.wait(lambda: app.window.status() == "question")  # in the window too
    take = json.loads(ask("GET", "/takes", headers={"X-Zong-Key": key}))["takes"][0]
    ask("POST", f"/takes/{take['id']}/answer", json.dumps({"name": "Harbor Lights"}),
        {"X-Zong-Key": key, "Content-Type": "application/json"})
    app.window.wait(lambda: app.window.status() == "filed")

    assert phone_said(on=False)["on"] is False and not config.load().phone
    with pytest.raises(OSError):
        ask("GET", "/")


def test_the_phones_port_taken_is_said(app, monkeypatch):
    import socket

    with socket.socket() as taken:
        taken.bind(("0.0.0.0", 0))
        taken.listen()
        monkeypatch.setattr(desktop.phone, "PORT", taken.getsockname()[1])
        app.do({"do": "phone", "on": True})
        app.window.wait(lambda: app.window.last("phone"))
    assert not app.window.last("phone")["on"] and "zong serve" in app.window.last("phone")["why"]


def test_a_library_renamed_in_finder_is_followed_without_a_question(app, zong, tone, tmp_path):
    from datetime import datetime

    add_take(zong.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, 1, 20, 0), [])
    old, new = zong.library.root, tmp_path / "renamed"
    old.rename(new)
    (old / ".incoming").mkdir(parents=True)  # what opening the library that isn't there anymore makes of it
    (old / ".incoming" / desktop.lib.LOCK).touch()
    assert saved(app, library=str(new))["event"] == "restart"
    assert config.load().library == str(new) and (new / "Harbor Lights").is_dir() and not old.exists()


def test_takes_waiting_in_a_library_are_still_asked_about(app, zong, tmp_path):
    (zong.library.incoming / "2026-06-01_20-00-00.wav").touch()
    assert saved(app, library=str(tmp_path / "elsewhere"))["moves"]


def test_a_song_is_added_then_removed_before_any_take(harbor, zong):
    def last(event, **asked):
        before = len(harbor.window.said)
        harbor.do(asked)
        harbor.window.wait(lambda: any(s["event"] == event for s in harbor.window.said[before:]))
        return next(s for s in harbor.window.said[before:] if s["event"] == event)

    assert last("added-song", do="add-song", title="Night River", artist="Them") == {
        "event": "added-song", "title": "Night River", "new": True}
    assert last("added-song", do="add-song", title="harbor lights") == {
        "event": "added-song", "title": "Harbor Lights", "new": False}
    assert "can't be called" in last("added-song", do="add-song", title="Unsorted")["why"]
    shown = last("song", do="song", title="Night River")
    assert shown["takes"] == [] and shown["original"] is None and zong.library.artist("Night River") == "Them"
    assert [s["title"] for s in last("songs", do="remove-song", title="Night River")["songs"]] == ["Harbor Lights"]
    assert "no takes" in last("error", do="remove-song", title="Harbor Lights")["text"]
    assert len(zong.library.takes_of("Harbor Lights")) == 1


@pytest.fixture
def singer(app, zong, monkeypatch):
    """The app, with Harbor Lights to sing along to: `sing(seconds)` is what the window sends as you do."""
    monkeypatch.setattr(rmvpe, "salience", lambda window, device=None: hearing(window, 0.0, 0.9))
    monkeypatch.setattr(originals, "sung_along", lambda songs: ["Harbor Lights"])
    add_take(zong.library, app.mic, "Harbor Lights", 0, 20, datetime(2026, 9, 1, 10, 0), ["something else"], metrics=Metrics(20, 0.02))
    app.window.wait(lambda: app._server)
    app.sing = app._server.sing
    app.sing.start("Harbor Lights", 8000)
    app.hear = lambda seconds: [app.sing.hear(np.sin(np.arange(8000) / 6).astype(np.float32) / 4) for _ in range(seconds)]
    return app


def test_a_take_recorded_while_singing_along_is_filed_under_that_song(singer, zong):
    singer.hear(3)  # not kept: it isn't being recorded yet
    assert singer.sing.record()
    singer.hear(25)
    assert singer.sing.finish() and not singer.sing.finish()
    singer.window.wait(lambda: singer.window.status() == "filed")
    shown = singer.window.last("takes")["takes"][0]
    assert shown["song"] == "Harbor Lights" and round(shown["seconds"]) == 25  # and it wasn't asked which song it is
    alone, along = zong.library.takes_of("Harbor Lights")
    assert (alone.sung_along, along.sung_along) == (False, True)
    assert "best" not in shown["result"]["rating"]  # those sung alone aren't compared with it
    assert [p.name for p in zong.library.incoming.iterdir()] == [".filing.lock"]
    song, = shelf.songs(zong.library, singer.settings.marks())
    first, second = shelf.song(zong.library, "Harbor Lights", singer.settings.marks(), Listener())["takes"]
    assert song["rating"] == second["overall"] != first["overall"] and second["sung_along"]  # the latest, however it was sung


def test_a_take_being_sung_is_kept_when_the_app_closes_and_filed_the_next_time(singer, zong):
    singer.filer.takes.put(None)  # it's busy, say
    singer.filer.join()
    singer.sing.record()
    singer.hear(25)
    singer.close()
    raw, = zong.library.waiting()
    assert zong.library.noted(raw) == Note("Harbor Lights", sung_along=True)
    assert "Filed 1 take" in zong("add").output and zong.library.takes_of("Harbor Lights")[-1].sung_along
    assert not zong.library.waiting() and not list(zong.library.incoming.glob("*.json"))


def test_a_take_sung_can_be_recorded_with_another_microphone(singer, zong, monkeypatch):
    monkeypatch.setattr(singer, "_list_microphones", lambda: ["Built-in", "Interface"])
    used, capture = [], recorder.capture
    monkeypatch.setattr(recorder, "capture", lambda dest, device, *rest: (used.append(device), capture(dest, device, *rest)))
    assert singer.sing.record("Interface")
    assert singer.window.last("level")  # how loud that one is
    assert singer.hear(2)[-1]  # your pitch is still read from the other
    assert singer.sing.finish()
    singer.window.wait(lambda: singer.window.status() == "filed")
    take = zong.library.takes_of("Harbor Lights")[-1]
    assert used == ["Interface"] and take.sung_along and audio.seconds(take.path) > 10  # what it heard, not the 2 s the window sent


def test_another_microphone_that_cannot_record_is_said_and_leaves_nothing(singer, zong, monkeypatch):
    monkeypatch.setattr(singer, "_list_microphones", lambda: ["Built-in", "Interface"])
    with pytest.raises(along.Unheard, match="“Headset” isn't connected"):
        singer.sing.record("Headset")

    def silent(dest, *_):
        shutil.copy(singer.mic, dest)
        raise recorder.MicrophoneLost

    monkeypatch.setattr(recorder, "capture", silent)
    with pytest.raises(along.Unheard, match="isn't sending any sound"):
        singer.sing.record("Interface")
    assert not singer.sing.recording and [p.name for p in zong.library.incoming.iterdir()] == [".filing.lock"]
    assert singer.sing.record()  # the one listened to still can


def test_another_microphone_lost_while_singing_ends_the_take_and_keeps_it(singer, zong, monkeypatch):
    monkeypatch.setattr(singer, "_list_microphones", lambda: ["Interface"])

    def unplugged(dest, device, channels, stopped, heard):
        shutil.copy(singer.mic, dest)
        heard(0.1, -20.0)
        raise recorder.MicrophoneLost

    monkeypatch.setattr(recorder, "capture", unplugged)
    assert singer.sing.record("Interface")
    singer.window.wait(lambda: singer.window.last("sung-lost"))
    assert "What came before is kept" in singer.window.last("error")["text"]
    assert singer.sing.finish()  # as the window then asks
    singer.window.wait(lambda: singer.window.status() == "filed")


def test_nothing_is_recorded_without_a_song(singer):
    singer.sing.stop()
    assert not singer.sing.record() and not singer.sing.finish()


def test_a_short_take_sung_can_be_discarded(singer, zong):
    singer.sing.record()
    singer.hear(5)
    singer.sing.stop()  # another song was picked, say
    assert singer.window.status() == "short"
    singer.do({"do": "discard", "take": singer.window.last("takes")["takes"][0]["id"]})
    singer.window.wait(lambda: singer.window.last("takes")["takes"] == [])
    assert [p.name for p in zong.library.incoming.iterdir()] == [".filing.lock"]


def test_the_library_stays_where_it_is_while_a_take_is_being_sung(singer, tmp_path):
    singer.sing.record()
    singer.do({"do": "save", "settings": {"library": str(tmp_path / "elsewhere")}})
    singer.window.wait(lambda: singer.window.last("unsaved"))
    assert "still working" in singer.window.last("unsaved")["why"]


def test_a_take_is_deleted_and_the_song_shown_without_it(harbor, zong, trashed):
    path = zong.library.songs()["Harbor Lights"][0]
    harbor.do({"do": "song", "title": "Harbor Lights"})
    harbor.window.wait(lambda: harbor.window.last("song"))
    assert harbor.window.last("song")["takes"][0]["file"] == path.name
    harbor.do({"do": "delete-take", "title": "Harbor Lights", "file": path.name})
    harbor.window.wait(lambda: path.name not in [take["file"] for take in harbor.window.last("song")["takes"]])
    assert not path.exists() and (trashed / path.name).exists()
    harbor.do({"do": "delete-take", "title": "Harbor Lights", "file": "../" + path.name})
    harbor.window.wait(lambda: "isn't there" in (harbor.window.last("error") or {"text": ""})["text"])


def test_a_take_asked_about_can_be_heard_then_deleted(app, zong, trashed, tmp_path):
    app.mic = recording(tmp_path, "sung.wav", seconds=25)
    record(app)
    app.window.wait(lambda: app.window.status() == "question")
    take = app.window.last("takes")["takes"][0]
    assert Path(take["path"]).is_file()
    app.do({"do": "answer", "take": take["id"], "answer": {"delete": True}})
    app.window.wait(lambda: app.window.last("takes")["takes"] == [])
    assert not zong.library.waiting() and not zong.library.unsorted() and [p.name for p in trashed.iterdir()] == [take["id"]]
    app.window.wait(lambda: app.window.last("done"))
    assert not app.window.last("error")


def test_a_take_the_trash_refuses_is_kept_and_the_next_ones_still_filed(app, zong, tmp_path, monkeypatch):
    def refused(path):
        raise OSError("no room")

    monkeypatch.setattr(library, "trash", refused)
    app.mic = recording(tmp_path, "sung.wav", seconds=25)
    record(app)
    app.window.wait(lambda: app.window.status() == "question")
    app.do({"do": "answer", "take": app.window.last("takes")["takes"][0]["id"], "answer": {"delete": True}})
    app.window.wait(lambda: app.window.status() == "failed")
    assert len(zong.library.waiting()) == 1 and not app.window.last("done") and app.filer.is_alive()


def test_a_take_whose_song_isnt_clear_doesnt_hold_up_the_next(app, zong, tone, rng, tmp_path):
    add_take(zong.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, 1, 20, 0), mishear(SONGS["Harbor Lights"], 0.3, rng))
    zong.heard = ["la la la"]
    record(app)
    app.window.wait(lambda: app.window.status() == "question")
    asked = app.window.last("takes")["takes"][0]["id"]

    zong.heard = mishear(SONGS["Harbor Lights"], 0.2, rng)
    raw = zong.library.incoming / "2026-09-22_18-30-00.wav"
    shutil.copy(app.mic, raw)
    app.session.add(raw, datetime(2026, 9, 22, 18, 30), 25, "waiting")
    app.filer.takes.put(raw)
    statuses = lambda: {take["id"]: take["status"] for take in app.window.last("takes")["takes"]}
    app.window.wait(lambda: statuses() == {asked: "question", raw.name: "filed"})

    app.do({"do": "answer", "take": asked, "answer": {"name": "Gravel Road"}})
    app.window.wait(lambda: statuses()[asked] == "filed")
    assert sorted(zong.library.songs()) == ["Gravel Road", "Harbor Lights"] and not zong.library.waiting()


def test_a_damaged_take_doesnt_keep_the_others_from_being_rated(app, zong, tone, monkeypatch):
    for day in (1, 2):
        add_take(zong.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, day, 20, 0), ["la la"])
    damaged = zong.library.songs()["Harbor Lights"][0]
    rate = desktop.feedback.rate

    def rating(songs, takes, *more, **how):
        if takes[0].path == damaged:
            raise desktop.audio.AudioError("Invalid data found")
        return rate(songs, takes, *more, **how)

    monkeypatch.setattr(desktop.feedback, "rate", rating)
    app.do({"do": "song", "title": "Harbor Lights"})
    app.window.wait(lambda: app.window.last("song") and app.window.last("song")["takes"][1]["rated"])
    assert damaged.name in app.window.last("error")["text"]


def test_rating_settings_that_contradict_each_other_are_said_and_the_usual_ones_used(zong):
    config.PATH.write_text(f'library = "{zong.library.root}"\npitch_best_cents = 40.0\n')
    app = desktop.App(window := Window())
    app.open()
    window.wait(lambda: window.last("songs"))
    assert "contradict each other" in window.last("error")["text"]
    assert app.settings.pitch_best_cents == config.Config().pitch_best_cents
    app.close()


def test_a_microphone_lost_is_said_and_the_take_kept(app, zong, monkeypatch):
    def unplugged(dest, *_):
        shutil.copy(app.mic, dest)
        raise recorder.MicrophoneLost

    monkeypatch.setattr(recorder, "capture", unplugged)
    app.do({"do": "record"})
    app.window.wait(lambda: app.window.status() == "question")
    assert "What came before is kept" in app.window.last("error")["text"]
