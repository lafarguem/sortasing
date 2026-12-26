"""Replaying a take over its song's melody (`zong replay`): the page that shows it (laying the melody
along a take is tested in core/src/follow.rs)."""

import http.client
import json
import threading
import webbrowser
from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pytest
from conftest import add_take
from test_melody import LINES, sing

from zong import replay

HOP = 0.02


def painted(melody, up: float = 0.0, seconds: float = 30.0) -> list[float | None]:
    """The pitch all through a take made up by test_melody.sing(): each of its notes held 0.4 s."""
    pitch: list[float | None] = [None] * round(seconds / HOP)
    for start, _, note in melody.notes:
        pitch[round(start / HOP):round((start + 0.4) / HOP)] = [note + up] * round(0.4 / HOP)
    return pitch


@pytest.fixture
def replayed(zong, tone, monkeypatch):
    """Harbor Lights with an original and a take, played 2 semitones up; `zong replay` shows `.shown` at `.opened`
    until Ctrl+C (at once)."""
    hum = np.zeros(8000, np.float32)
    path = add_take(zong.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, 1, 20, 0), LINES)
    zong.library.save_melody(path, sing(shift=2))
    zong.library.set_original("Harbor Lights", sing(), "original.mp3", contour=painted(sing()),
                              stems=SimpleNamespace(accompaniment=hum, vocals=hum, rate=8000))
    seen = SimpleNamespace(shown=None, opened=[], sung=painted(sing(shift=2), up=-12), path=path)

    class Server:
        server_port = 4321

        def __init__(self, shown, port=0):
            seen.shown, seen.port = shown, port

        def serve_forever(self):
            raise KeyboardInterrupt

        def server_close(self):
            seen.closed = True

    monkeypatch.setattr(replay, "Server", Server)
    monkeypatch.setattr(replay, "sung", lambda path, device=None: seen.sung)
    monkeypatch.setattr(webbrowser, "open", seen.opened.append)
    return seen


def test_shed_replay_lays_the_melody_along_the_latest_take_and_opens_its_page(zong, replayed):
    result = zong("replay", "harbor")

    output = " ".join(result.output.split())
    assert result.exit_code == 0, result.output
    assert "▶ Harbor Lights, take 1 of 1, recorded 2026-06-01 20:00, over its melody: http://127.0.0.1:4321/" in output
    assert "Your instrument plays 2 semitones over the original, so the melody was shifted to match." in output
    assert replayed.opened == ["http://127.0.0.1:4321/"] and replayed.closed
    shown = replayed.shown.shown()
    assert shown["title"] == "Harbor Lights" and shown["take"] == "take 1 of 1, recorded 2026-06-01 20:00"
    assert [line["text"] for line in shown["lines"]] == LINES and shown["notes"] is None
    assert shown["sung"] == {"hop": HOP, "pitch": replayed.sung} and not shown["sits"]
    both = [(mine, theirs) for mine, theirs in zip(replayed.sung, shown["contour"]["pitch"]) if mine is not None]
    assert sum(theirs == mine for mine, theirs in both) > 0.95 * len(both)  # drawn where it was sung
    assert replayed.shown.audio[:3] in (b"ID3", b"\xff\xfb\x90") or replayed.shown.audio[0] == 0xFF  # an mp3


def test_shed_replay_says_where_the_voice_sits_and_when_it_sings_in_another_key(zong, replayed):
    def sings(take):
        zong.library.save_melody(replayed.path, take)
        replayed.sung = painted(take)

    sings(sing(shift=2, off=-0.4))
    assert "Your voice sits about 40¢ under the melody throughout. The page can shift the melody to match it" in " ".join(
        zong("replay", "harbor").output.split())
    assert replayed.shown.shown()["sits"] and replayed.shown.lean == pytest.approx(-0.4, abs=0.02)

    sings(sing(shift=2, voice_shift=7))  # the chords say 2 semitones up, the voice sings 7 up
    output = " ".join(zong("replay", "harbor", "--take", "1", "--port", "9000").output.split())
    assert "Your instrument plays 2 semitones over the original, so the melody was shifted to match." in output
    assert ("You sing the melody about 5 semitones over where your instrument plays it, so it's drawn where "
            "you sing it.") in output
    assert replayed.port == 9000 and (replayed.shown.key, replayed.shown.apart) == (2, 5)


def test_shed_replay_needs_a_take_and_an_original_that_keeps_the_melody_all_through(zong, replayed, tone):
    assert "“Harbor Lights” has 1 take: --take goes from 1 to 1." in zong("replay", "harbor", "-t", "3").output
    zong.library.set_original("Harbor Lights", sing(), "original.mp3")  # as before v0.9
    result = zong("replay", "harbor")
    assert result.exit_code == 1 and "Set it again: zong original 'Harbor Lights' --search" in " ".join(
        result.output.split())
    add_take(zong.library, tone, "Winter Town", 2, 7, datetime(2026, 6, 1, 20, 0), LINES)
    result = zong("replay", "winter")
    assert result.exit_code == 1 and "“Winter Town” has no original to replay a take over." in result.output
    assert replayed.opened == []


@pytest.fixture
def page():
    """`zong replay`'s page, on a free port."""
    shown = replay.Replay("Harbor Lights", "take 2 of 3", [None, -3.0], [None, -3.5], [[0.0, 0.5, -3.0]],
                          [{"text": "Fall back", "start": 0.0, "end": 0.5, "words": [["fall", 0.0, 0.5]]}], 2, 0,
                          -0.5, b"the take")
    running = replay.Server(shown)
    threading.Thread(target=running.serve_forever, daemon=True).start()
    yield running.server_port
    running.shutdown()
    running.server_close()


def get(port: int, path: str, host: str | None = None) -> tuple[int, bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    connection.request("GET", path, headers={"Host": host} if host else {})
    response = connection.getresponse()
    return response.status, response.read()


def test_the_page_gets_the_take_and_what_to_draw_over_it(page):
    status, body = get(page, "/")
    assert status == 200 and b'<body data-only="replay">' in body and b'id="tab-replay"' in body  # zong serve's page
    status, body = get(page, "/replay/take")
    assert status == 200 and json.loads(body) == {
        "title": "Harbor Lights", "take": "take 2 of 3", "lean": -0.5, "sits": True, "notes": [[0.0, 0.5, -3.0]],
        "lines": [{"text": "Fall back", "start": 0.0, "end": 0.5, "words": [["fall", 0.0, 0.5]]}],
        "contour": {"hop": HOP, "pitch": [None, -3.5]}, "sung": {"hop": HOP, "pitch": [None, -3.0]}}
    assert get(page, "/replay/audio") == (200, b"the take")
    assert get(page, "/takes")[0] == 404  # nothing else of zong serve's
    assert get(page, "/replay/take", host="zong.example")[0] == 404  # a site whose name leads here


def test_takes_replayed_from_the_phone_are_laid_once_and_the_latest_few_kept():
    laid = []
    session = replay.Session(lambda: [{"title": "Harbor Lights", "takes": ["2026-06-01 20:00"]}],
                             lambda title, number: laid.append(number) or (title, number))

    assert session.songs() == [{"title": "Harbor Lights", "takes": ["2026-06-01 20:00"]}]
    assert session.take("Harbor Lights", 1) == session.take("Harbor Lights", 1) == ("Harbor Lights", 1)
    for number in (2, 3, 4, 1):
        session.take("Harbor Lights", number)
    assert laid == [1, 2, 3, 4, 1]  # the first one was let go, three takes on


def test_shed_serve_replays_any_take_of_a_song_whose_original_keeps_its_melody(zong, replayed, monkeypatch, tone):
    from test_phone import FakeServer

    from zong import phone

    served, devices = [], []
    monkeypatch.setattr(phone, "Server", lambda *args, **kwargs: served.append(kwargs["replay"]) or FakeServer(*args))
    monkeypatch.setattr(replay, "sung", lambda path, device=None: devices.append(device) or replayed.sung)
    add_take(zong.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, 2, 21, 0), LINES)  # filed without its words
    add_take(zong.library, tone, "Winter Town", 2, 7, datetime(2026, 6, 1, 20, 0), LINES)  # no original

    result = zong("serve")

    assert "Replay, on the page, plays one of your takes of those songs" in " ".join(result.output.split())
    assert served[0].songs() == [{"title": "Harbor Lights", "takes": ["2026-06-01 20:00", "2026-06-02 21:00"]}]
    shown = served[0].take("Harbor Lights", 1)
    assert shown.take == "take 1 of 2, recorded 2026-06-01 20:00" and shown.key == 2 and devices == ["cpu"]
    assert served[0].take("Harbor Lights", 2).key == 0 and zong.transcribed == []  # laid by its melody alone
    for title, number in (("Harbor Lights", 3), ("Harbor Lights", 0), ("Winter Town", 1), ("Gravel Road", 1)):
        with pytest.raises(ValueError):
            served[0].take(title, number)


def test_a_take_kept_as_apple_lossless_is_played_as_an_mp3(tone, tmp_path):
    from zong import audio

    audio.export(tone, tmp_path / "take.m4a", 0, 3)
    audio.export(tone, tmp_path / "take.mp3", 0, 3)
    played = replay.listenable(tmp_path / "take.m4a")
    (tmp_path / "played.mp3").write_bytes(played)
    assert len(audio.load(tmp_path / "played.mp3")) == pytest.approx(3 * audio.SAMPLE_RATE, rel=0.05)
    assert replay.listenable(tmp_path / "take.mp3") == (tmp_path / "take.mp3").read_bytes()


def test_a_take_is_laid_again_once_its_number_is_anothers():
    laid, version = [], ["a"]
    session = replay.Session(lambda: [], lambda title, number: laid.append(number) or len(laid), lambda title, number: version[0])
    assert (session.take("Harbor Lights", 2), session.take("Harbor Lights", 2)) == (1, 1)
    version[0] = "b"
    assert session.take("Harbor Lights", 2) == 2
