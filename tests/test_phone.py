"""Recording from a phone (`zong serve`): the page, and the takes it sends, over a real HTTPS connection."""

import contextlib
import http.client
import json
import re
import shutil
import ssl
import stat
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from conftest import SONGS, add_take, hearing, mishear, recording
from test_melody import LINES, sing

from zong import along, audio, cli, config, filing, isolate, phone, rmvpe
from zong.library import Library, Note
from zong.listener import Listener


@pytest.fixture
def server(tmp_path):
    """`zong serve`'s server on a free port, for a library in tmp_path."""
    songs = Library(tmp_path / "lib")
    cert, key, secret = phone.credentials(tmp_path / "phone")
    received = []
    running = phone.Server(songs, secret, cert, key, 0, lambda *take: received.append(take), max_bytes=5_000_000)
    threading.Thread(target=running.serve_forever, daemon=True).start()
    yield SimpleNamespace(port=running.server_address[1], secret=secret, songs=songs, received=received,
                          session=running.session, running=running)
    running.shutdown()
    running.server_close()


def request(server, method, path, body=None, headers=None):
    connection = http.client.HTTPSConnection("127.0.0.1", server.port, context=ssl._create_unverified_context(),
                                             timeout=30)  # the certificate is Zong's own, as the phone sees it
    try:
        connection.request(method, path, body=body, headers=headers or {})
    except BrokenPipeError:
        pass  # refused before it was all sent: the answer says why
    response = connection.getresponse()
    return response.status, response.read()


def until(condition, seconds=10):
    """Wait for another thread to get there: a test fails, rather than hangs, if it never does."""
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


def upload(server, body, key=None, started=None, content_type="audio/webm"):
    headers = {"X-Zong-Key": server.secret if key is None else key, "Content-Type": content_type}
    if started:
        headers["X-Recorded-At"] = str(int(started.timestamp() * 1000))
    status, answer = request(server, "POST", "/takes", body, headers)
    return status, json.loads(answer or b"{}")


def recorded(tmp_path, source, seconds):
    """What a phone's browser records: Opus in WebM."""
    path = tmp_path / "take.webm"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"{source}:duration={seconds}",
                    "-codec:a", "libopus", str(path)], check=True)
    return path.read_bytes()


def test_the_certificate_and_the_secret_are_made_once(tmp_path):
    cert, key, secret = phone.credentials(tmp_path / "phone")
    assert phone.credentials(tmp_path / "phone") == (cert, key, secret)  # a bookmarked link keeps working
    assert stat.S_IMODE(key.stat().st_mode) == 0o600 and stat.S_IMODE(key.parent.stat().st_mode) == 0o700
    assert len(secret) >= 20


def test_the_page_opens_only_with_the_links_key(server):
    status, page = request(server, "GET", f"/?key={server.secret}")
    assert status == 200 and b"getUserMedia" in page and b"echoCancellation: false" in page
    assert request(server, "GET", "/")[0] == 403
    assert request(server, "GET", "/?key=guess")[0] == 403


def test_a_take_from_the_phone_waits_to_be_filed(server, tmp_path):
    started = (datetime.now() - timedelta(minutes=5)).replace(microsecond=0)

    status, answer = upload(server, recorded(tmp_path, "sine=frequency=196", 25), started=started)

    assert status == 200, answer
    [raw] = server.songs.waiting()
    assert raw.name == f"{started:%Y-%m-%d_%H-%M-%S}.wav"  # when the phone started recording
    assert answer["seconds"] == pytest.approx(25, abs=0.2) and answer["waiting"] == 1
    assert len(audio.load(raw)) / audio.SAMPLE_RATE == pytest.approx(25, abs=0.2)
    assert server.received == [(raw, answer["seconds"], 1)]
    assert sorted(p.name for p in server.songs.incoming.iterdir()) == [raw.name]  # nothing else left behind


@pytest.mark.parametrize("sent, status, error", [
    ("silence", 422, "the recording is silent"),
    ("not audio", 422, "isn't audio that can be read"),
    ("nothing", 411, "nothing was sent"),
    ("too much", 413, "too long"),  # the server in these tests takes 5 MB at most
])
def test_a_take_that_isnt_worth_keeping_is_refused(server, tmp_path, sent, status, error):
    if sent == "too much":  # refused as soon as its size is known: only the size is sent
        answer = request(server, "POST", "/takes", headers={"X-Zong-Key": server.secret, "Content-Length": "6000000"})
        answer = answer[0], json.loads(answer[1])
    else:
        body = {"silence": lambda: recorded(tmp_path, "anullsrc=r=48000:cl=mono", 5), "not audio": lambda: b"hello",
                "nothing": lambda: b""}[sent]()
        answer = upload(server, body)
    assert answer[0] == status and error in answer[1]["error"]
    assert list(server.songs.incoming.iterdir()) == [] and server.received == []


def test_starting_doesnt_look_up_the_macs_name(tmp_path, monkeypatch):
    monkeypatch.setattr(phone.socket, "getfqdn", lambda *args: pytest.fail("looked this Mac's name up"))
    cert, key, secret = phone.credentials(tmp_path / "phone")
    phone.Server(Library(tmp_path / "lib"), secret, cert, key, 0, lambda *take: None).server_close()


def test_nobody_else_can_send_takes(server, tmp_path):
    status, answer = upload(server, recorded(tmp_path, "sine=frequency=196", 5), key="guess")
    assert status == 403 and server.songs.waiting() == []


class FakeServer:
    """Stands in for phone.Server: stops as soon as it starts, as if you'd pressed Ctrl+C."""

    def __init__(self, songs, *args, **kwargs):
        self.songs = songs

    def serve_forever(self):
        raise KeyboardInterrupt

    def close_pages(self):
        self.songs.pages_closed = True

    def server_close(self):
        pass


def test_shed_serve_shows_the_link_and_what_to_expect(zong, monkeypatch):
    monkeypatch.setattr(phone, "Server", FakeServer)
    monkeypatch.setattr(phone, "addresses", lambda: ["192.168.1.23", "10.0.0.5"])

    result, later = zong("serve"), zong("serve", "--later")

    assert result.exit_code == 0, result.output
    secret = (zong.library.root.parent / "settings" / "phone" / "secret").read_text()
    assert f"https://192.168.1.23:{phone.PORT}/?key={secret}" in result.output
    output = " ".join(result.output.split())
    assert f"another of this Mac's networks: https://10.0.0.5:{phone.PORT}/?key={secret}" in output
    assert "Go on anyway (Advanced, then Proceed)" in output and "▀" in result.output  # the QR code
    assert "filed here as they come, and the page shows how they rated" in output
    assert "wait here to be filed: file them with zong add" in " ".join(later.output.split())


def test_a_take_left_half_filed_waits_to_be_filed_again(zong, monkeypatch):
    monkeypatch.setattr(phone, "Server", FakeServer)
    stuck = zong.library.incoming / "2026-09-22_18-30-00.wav.filing"  # `zong serve` stopped for good while filing it
    stuck.write_bytes(b"")
    zong("serve")
    assert [p.name for p in zong.library.waiting()] == ["2026-09-22_18-30-00.wav"]


def test_a_port_in_use_is_reported(zong, monkeypatch):
    def taken(*args, **kwargs):
        raise OSError(48, "Address already in use")

    monkeypatch.setattr(phone, "Server", taken)
    result = zong("serve", "--port", "8765")
    assert result.exit_code == 1 and "Can't use port 8765: Address already in use" in " ".join(result.output.split())


IFCONFIG = """lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
\tinet 127.0.0.1 netmask 0xff000000
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet6 fe80::1c2b:3d4e%en0 prefixlen 64 secured scopeid 0xe
\tinet 192.168.1.11 netmask 0xffffff00 broadcast 192.168.1.255
bridge0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet 169.254.12.3 netmask 0xffff0000
en7: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet 169.254.40.1 netmask 0xffff0000
\tinet 10.0.0.5 netmask 0xffffff00 broadcast 10.0.0.255
utun4: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1280
\tinet 192.168.123.8 --> 192.168.123.8 netmask 0xffffff00
"""


@pytest.mark.parametrize("used, expected", [
    ("192.168.123.8", ["192.168.1.11", "10.0.0.5"]),  # a VPN is on: its address is no use to the phone
    ("10.0.0.5", ["10.0.0.5", "192.168.1.11"]),  # the network the Mac uses the most comes first
])
def test_the_link_uses_the_macs_address_on_its_local_networks(monkeypatch, used, expected):
    monkeypatch.setattr(phone.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=IFCONFIG))
    monkeypatch.setattr(phone, "_address_used", lambda: used)
    assert phone.addresses() == expected


def test_without_a_local_network_the_link_uses_what_the_mac_does(monkeypatch):
    monkeypatch.setattr(phone.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout="lo0: flags=8049<UP>\n"))
    monkeypatch.setattr(phone, "_address_used", lambda: "127.0.0.1")
    assert phone.addresses() == ["127.0.0.1"]


def test_the_phone_answers_which_song_a_take_is():
    session = phone.Session()
    take = session.add(Path("2026-09-22_18-30-00.wav"), datetime(2026, 9, 22, 18, 30), 191.5, "waiting")
    asked = []
    thread = threading.Thread(target=lambda: asked.append(session.ask(take, ["Harbor Lights (your songs)"])), daemon=True)
    thread.start()
    until(lambda: session.takes()[0]["status"] == "question")

    assert session.takes()[0]["options"] == ["Harbor Lights (your songs)"]
    for wrong in ({"option": 1}, {"option": True}, {"name": "  "}, {"unsorted": False}, {"option": 0, "name": "x"}, []):
        assert not session.answer(take, wrong)
    assert session.answer(take, {"option": 0})
    thread.join(5)
    assert asked == [{"option": 0}] and session.takes()[0]["status"] == "filing" and "options" not in session.takes()[0]
    assert not session.answer(take, {"option": 0})  # it isn't asking any more


def test_a_question_left_unanswered_ends_with_shed_serve():
    session = phone.Session()
    take = session.add(Path("take.wav"), datetime.now(), 30, "waiting")
    asked = []
    thread = threading.Thread(target=lambda: asked.append(session.ask(take, [])), daemon=True)
    thread.start()
    session.stop()
    thread.join(5)
    assert asked == [None]


def test_the_page_follows_its_takes_and_answers_questions(server):
    take = server.songs.incoming / "2026-09-22_18-30-00.wav"
    server_session = server.session
    server_session.add(take, datetime(2026, 9, 22, 18, 30), 30, "waiting")
    threading.Thread(target=lambda: server_session.ask(take.name, ["Harbor Lights (your songs)"]), daemon=True).start()
    until(lambda: server_session.takes()[0]["status"] == "question")
    key = {"X-Zong-Key": server.secret}

    status, answer = request(server, "GET", "/takes", headers=key)
    assert status == 200 and json.loads(answer)["takes"][0]["options"] == ["Harbor Lights (your songs)"]
    assert request(server, "GET", "/takes")[0] == 403
    answered = f"/takes/{take.name}/answer"
    assert request(server, "POST", answered, b'{"option": 0}', {"Content-Type": "application/json"})[0] == 403
    assert request(server, "POST", answered, b'{"option": 5}', key)[0] == 409  # not one of its options
    assert request(server, "POST", answered, b'{"option": 0}', key)[0] == 200


@pytest.fixture
def phone_take(zong, tmp_path):
    """A take from the phone, waiting to be filed, and the session the page follows it by."""
    raw = zong.library.raw_path(datetime(2026, 9, 22, 18, 30))
    shutil.copy(recording(tmp_path, "sent.wav"), raw)
    session = phone.Session()
    session.add(raw, datetime(2026, 9, 22, 18, 30), 25, "waiting")
    return SimpleNamespace(raw=raw, session=session, file=lambda: filing.file_sent(
        raw, zong.library, config.load(), session, None, cli.terminal))


def test_a_take_from_the_phone_is_filed_and_its_rating_shown_there(zong, phone_take, tone, rng):
    add_take(zong.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, 1, 20, 0), mishear(SONGS["Harbor Lights"], 0.3, rng))
    zong.heard = mishear(SONGS["Harbor Lights"], 0.3, rng, keep=0.6)

    phone_take.file()

    [take] = phone_take.session.takes()
    assert take["status"] == "filed", take
    assert take["result"]["song"] == "Harbor Lights" and (take["result"]["take"], take["result"]["of"]) == (2, 2)
    assert take["result"]["rating"].startswith("Rated 9.2/10 · pitch 10.0/10 (10¢ off) · timing 8.0/10")
    assert zong.library.waiting() == [] and list(zong.library.incoming.iterdir()) == []


@pytest.mark.parametrize("answer, song", [({"name": "Gravel Road"}, "Gravel Road"), ({"unsorted": True}, None)])
def test_the_phone_is_asked_when_the_song_isnt_clear(zong, phone_take, rng, answer, song):
    zong.heard = mishear(SONGS["Gravel Road"], 0.3, rng)  # a song you haven't filed yet: nothing to go by
    filing = threading.Thread(target=phone_take.file, daemon=True)
    filing.start()
    until(lambda: phone_take.session.takes()[0]["status"] == "question")
    assert zong.library.waiting() == []  # set aside while it's being filed: `zong add` can't file it twice

    assert phone_take.session.answer(phone_take.raw.name, answer)
    filing.join(30)

    assert phone_take.session.takes()[0]["status"] == "filed"
    assert (len(zong.library.takes_of(song)) if song else len(zong.library.unsorted())) == 1


def test_a_take_can_be_deleted_before_its_filed(zong, phone_take, rng, trashed, monkeypatch):
    phone.discard(phone_take.session, zong.library, phone_take.raw.name)  # it's waiting
    assert [p.name for p in trashed.iterdir()] == [phone_take.raw.name] and phone_take.session.takes() == []
    phone_take.file()  # its turn comes all the same
    assert phone_take.session.takes() == [] and zong.library.songs() == {} and zong.library.waiting() == []


@pytest.mark.parametrize("at", ["Separating", "Transcribing", "Rating", "saved"])
def test_a_take_can_be_deleted_while_its_filed(zong, phone_take, rng, trashed, monkeypatch, tone, at):
    add_take(zong.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, 1, 20, 0), mishear(SONGS["Harbor Lights"], 0.3, rng))
    zong.heard = mishear(SONGS["Harbor Lights"], 0.3, rng, keep=0.6)
    drop = lambda: phone.discard(phone_take.session, zong.library, phone_take.raw.name)
    listener = Listener()
    if at == "saved":
        listener.filed = lambda filed: drop()
    else:
        listener.step = lambda doing: contextlib.nullcontext(doing.startswith(at) and drop())
    filing.file_sent(phone_take.raw, zong.library, config.load(), phone_take.session, None, listener)
    assert phone_take.session.takes() == [] and len(list(trashed.iterdir())) == 1
    assert len(zong.library.songs()["Harbor Lights"]) == 1 and list(zong.library.incoming.iterdir()) == []


def test_stopping_before_the_phone_answers_leaves_the_take_waiting(zong, phone_take, rng):
    zong.heard = ["la la la"]
    filing = threading.Thread(target=phone_take.file, daemon=True)
    filing.start()
    until(lambda: phone_take.session.takes()[0]["status"] == "question")

    phone_take.session.stop()
    filing.join(30)

    assert phone_take.session.takes()[0]["status"] == "kept"
    assert zong.library.waiting() == [phone_take.raw] and zong.library.unsorted() == []
    assert [p.name for p in zong.library.incoming.iterdir()] == [phone_take.raw.name]  # nothing else left behind


def test_a_take_that_cant_be_filed_waits_for_shed_add(zong, phone_take, monkeypatch):
    def crash(*_, **__):
        raise RuntimeError("Demucs ran out of memory")

    monkeypatch.setattr(isolate, "separate", crash)
    phone_take.file()

    [take] = phone_take.session.takes()
    assert take["status"] == "failed" and take["error"].startswith("Demucs ran out of memory. It waits on your Mac")
    assert zong.library.waiting() == [phone_take.raw]


def test_a_take_sent_from_the_phone_comes_back_filed(zong, tmp_path, tone, rng):
    add_take(zong.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, 1, 20, 0), mishear(SONGS["Harbor Lights"], 0.3, rng))
    zong.heard = mishear(SONGS["Harbor Lights"], 0.3, rng, keep=0.6)
    cert, key, secret = phone.credentials(tmp_path / "phone")
    session = phone.Session()
    filer = filing.Filer(zong.library, config.load(), session, None, cli.terminal)
    running = phone.Server(zong.library, secret, cert, key, 0, lambda raw, *_: filer.takes.put(raw), session, filing=True)
    filer.start()
    threading.Thread(target=running.serve_forever, daemon=True).start()
    server = SimpleNamespace(port=running.server_address[1], secret=secret)
    try:
        status, sent = upload(server, recorded(tmp_path, "sine=frequency=196", 25))
        assert status == 200 and sent["id"]
        for _ in range(300):
            takes = json.loads(request(server, "GET", "/takes", headers={"X-Zong-Key": secret})[1])["takes"]
            if takes[0]["status"] not in ("waiting", "filing"):
                break
            time.sleep(0.1)
        assert takes[0]["status"] == "filed" and takes[0]["result"]["song"] == "Harbor Lights"
    finally:
        filer.takes.put(None)
        running.shutdown()
        running.server_close()


def test_the_phone_is_shown_the_lines_furthest_from_the_melody(zong, phone_take, tone, rng):
    from test_melody import LINES, sing

    add_take(zong.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, 1, 20, 0), LINES)
    zong.library.set_original("Harbor Lights", sing(), "original.mp3")
    zong.heard, zong.melody = mishear(SONGS["Harbor Lights"], 0.2, rng), sing(off=-1.0)  # a semitone under

    phone_take.file()

    result = phone_take.session.takes()[0]["result"]
    assert result["rating"].startswith("Rated 3.2/10 · pitch 0.0/10 (100¢ off the melody · 100¢ under)")
    assert result["notes"] == ["Your lines sit about a semitone under the melody."]
    assert result["furthest"][0] == {"time": "0:01", "text": LINES[0], "off": "100¢ under"}
    assert result["closest"] == []  # none is close


def test_the_phone_is_shown_the_lines_closest_to_the_melody_too(zong, phone_take, tone, rng):
    from test_melody import LINES, lines_off, sing

    add_take(zong.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, 1, 20, 0), LINES)
    zong.library.set_original("Harbor Lights", sing(), "original.mp3")
    zong.heard, zong.melody = mishear(SONGS["Harbor Lights"], 0.2, rng), lines_off({0: 8, 3: -100})

    phone_take.file()

    result = phone_take.session.takes()[0]["result"]
    assert [line["off"] for line in result["furthest"]] == ["100¢ under"]
    assert result["closest"][0] == {"time": "0:05", "text": LINES[1], "off": "0¢"}
    assert [line["text"] for line in result["closest"]] == [LINES[1], LINES[2], LINES[4]]  # at 0¢, and the first line 8¢ over


@pytest.fixture
def singing(tmp_path, monkeypatch):
    """`zong serve`'s server, with Harbor Lights to sing along to; the pitch tracker hears an A4, surely."""
    monkeypatch.setattr(rmvpe, "salience", lambda window, device=None: hearing(window, 0.0, 0.9))
    songs = Library(tmp_path / "lib")
    cert, key, secret = phone.credentials(tmp_path / "phone")
    (tmp_path / "band.mp3").write_bytes(b"the band")
    (tmp_path / "voice.mp3").write_bytes(b"the singer")
    session = along.Session(lambda title: along.Song(title, along.lines(sing()), [0.0, None, 2.0], 1,
                                                     tmp_path / "band.mp3", tmp_path / "voice.mp3"), ["Harbor Lights"])
    running = phone.Server(songs, secret, cert, key, 0, lambda *take: None, sing=session)
    threading.Thread(target=running.serve_forever, daemon=True).start()
    yield SimpleNamespace(port=running.server_address[1], secret=secret, running=running)
    running.shutdown()
    running.server_close()


def sing_request(server, path, body=None, key=None, raw=False):
    headers = {"X-Zong-Key": server.secret if key is None else key}
    if isinstance(body, dict):
        body = json.dumps(body).encode()
    status, answer = request(server, "GET" if body is None else "POST", path, body, headers)
    return status, answer if raw else json.loads(answer or b"{}")


def test_the_page_sings_along_to_a_song(singing):
    status, answer = sing_request(singing, "/sing")
    assert status == 200 and answer == {"available": True, "songs": ["Harbor Lights"]}
    assert sing_request(singing, "/sing", key="guess")[0] == 403
    assert sing_request(singing, "/sing/song?title=Winter%20Town")[0] == 404

    status, song = sing_request(singing, "/sing/song?title=Harbor%20Lights")
    assert status == 200 and song["title"] == "Harbor Lights" and song["octaves"] == 1
    assert song["contour"] == {"hop": 0.02, "pitch": [0.0, None, 2.0]} and song["lines"][0]["text"] == LINES[0]
    assert sing_request(singing, "/sing/audio?title=Harbor%20Lights&part=band", raw=True) == (200, b"the band")
    assert sing_request(singing, "/sing/audio?title=Harbor%20Lights&part=voice", raw=True) == (200, b"the singer")
    assert sing_request(singing, "/sing/audio?title=Harbor%20Lights&part=drums")[0] == 404

    piece = np.full(14_400, 3000, "<i2").tobytes()  # 0.3 s
    assert sing_request(singing, "/sing/audio", piece)[0] == 409  # not started
    assert sing_request(singing, "/sing/start", {"song": "Harbor Lights"})[0] == 400  # at what rate?
    assert sing_request(singing, "/sing/start", {"song": "Winter Town", "rate": 48_000})[0] == 404
    assert sing_request(singing, "/sing/start", {"song": "Harbor Lights", "rate": 48_000})[0] == 200
    status, answer = sing_request(singing, "/sing/audio", piece)
    assert status == 200 and answer["read"][0] == [0.0, 0.0, 0.9] and answer["read"][-1][0] == pytest.approx(0.18)
    assert sing_request(singing, "/sing/audio", b"\0\0\0")[0] == 400  # not 16-bit samples
    assert sing_request(singing, "/sing/record", b"")[0] == 409  # only the app's window records you
    assert sing_request(singing, "/sing/stop", b"")[0] == 200
    assert sing_request(singing, "/sing/audio", piece)[0] == 409


def test_a_connection_is_kept_for_the_next_request(singing):
    connection = http.client.HTTPSConnection("127.0.0.1", singing.port, context=ssl._create_unverified_context(),
                                             timeout=30)
    for _ in range(3):  # http.client would raise on a connection the server closed
        connection.request("GET", "/sing", headers={"X-Zong-Key": singing.secret})
        response = connection.getresponse()
        assert response.status == 200 and json.loads(response.read())["available"]
        assert not response.will_close
    connection.request("GET", "/sing", headers={"X-Zong-Key": "guess"})
    assert connection.getresponse().will_close  # refused: it starts afresh


def test_the_page_replays_a_take(tmp_path):
    from zong import replay

    shown = replay.Replay("Harbor Lights", "take 1 of 1", [None, -3.0], [None, -3.5], None, [], 0, 0, 0.0, b"the take")

    def prepare(title, number):
        if (title, number) != ("Harbor Lights", 1):
            raise ValueError(title)
        return shown

    session = replay.Session(lambda: [{"title": "Harbor Lights", "takes": ["2026-06-01 20:00"]}], prepare)
    cert, key, secret = phone.credentials(tmp_path / "phone")
    running = phone.Server(Library(tmp_path / "lib"), secret, cert, key, 0, lambda *take: None, replay=session)
    threading.Thread(target=running.serve_forever, daemon=True).start()
    served = SimpleNamespace(port=running.server_address[1], secret=secret)
    try:
        assert sing_request(served, "/replay") == (200, {"available": True, "songs": session.songs()})
        assert sing_request(served, "/replay", key="guess")[0] == 403
        status, take = sing_request(served, "/replay/take?title=Harbor%20Lights&take=1")
        assert status == 200 and take == shown.shown()
        assert sing_request(served, "/replay/audio?title=Harbor%20Lights&take=1", raw=True) == (200, b"the take")
        for asked in ("title=Harbor%20Lights&take=2", "title=Winter%20Town&take=1", "title=Harbor%20Lights&take=one",
                      "title=Harbor%20Lights"):
            assert sing_request(served, f"/replay/take?{asked}")[0] == 404
        assert sing_request(served, "/replay/video?title=Harbor%20Lights&take=1")[0] == 404
    finally:
        running.shutdown()
        running.server_close()


def test_a_server_with_nothing_to_sing_along_to_says_so(server):
    assert sing_request(server, "/replay") == (200, {"available": False, "songs": []})
    assert sing_request(server, "/replay/take?title=Harbor%20Lights&take=1")[0] == 404
    assert sing_request(server, "/sing") == (200, {"available": False, "songs": []})
    assert sing_request(server, "/sing/song?title=Harbor%20Lights")[0] == 404
    assert sing_request(server, "/sing/start", {"song": "Harbor Lights", "rate": 48_000})[0] == 404


def test_shed_serve_offers_to_sing_along_to_the_songs_whose_recording_is_kept(zong, monkeypatch, tone, tmp_path):
    served = []
    monkeypatch.setattr(phone, "Server", lambda *args, **kwargs: served.append(kwargs["sing"]) or FakeServer(*args))
    add_take(zong.library, tone, "Harbor Lights", 2, 7, datetime(2026, 6, 1, 20, 0), LINES)
    zong.library.set_original("Harbor Lights", sing(), "original.mp3")  # as before recordings were kept

    result = zong("serve")
    assert served[0].titles == []
    assert "To sing along to a song on the page, set its original again" in " ".join(result.output.split())

    zong.melody = sing()
    assert zong("original", "harbor", str(recording(tmp_path, "original.mp3"))).exit_code == 0
    result = zong("serve")
    assert served[1].titles == ["Harbor Lights"]
    assert "Sing, on the page, plays a song's original in your headphones" in " ".join(result.output.split())
    song = served[1].song("Harbor Lights")
    assert song["octaves"] == 0 and song["contour"]["pitch"][0] == -12.0 and len(song["lines"]) == 6


def tune_request(server, query, body, key=None):
    status, answer = request(server, "POST", f"/tune/audio?{query}", body,
                             {"X-Zong-Key": server.secret if key is None else key})
    return status, json.loads(answer or b"{}")


def test_the_page_tunes_a_guitar(server):
    status, answer = request(server, "GET", "/tune", headers={"X-Zong-Key": server.secret})
    known = json.loads(answer)
    assert status == 200 and known["tunings"][0] == {"name": "Standard", "strings": ["E2", "A2", "D3", "G3", "B3", "E4"]}
    assert "Drop D" in [tuning["name"] for tuning in known["tunings"]] and known["seconds"] == 0.4
    assert request(server, "GET", "/tune", headers={"X-Zong-Key": "guess"})[0] == 403

    rate = 48_000
    t = np.arange(int(known["seconds"] * rate)) / rate  # an A string 12¢ flat, as the page sends it
    plucked = (8000 * sum(np.sin(2 * np.pi * k * 110 * 2 ** (-0.12 / 12) * t) / k for k in (1, 2, 3))).astype("<i2").tobytes()
    status, answer = tune_request(server, f"rate={rate}&tuning=Standard", plucked)
    assert status == 200 and answer["reading"]["string"] == 1 and answer["reading"]["cents"] == pytest.approx(-12, abs=1)
    assert answer["reading"]["advice"] == "tune up ↑ (12¢ flat)"
    status, answer = tune_request(server, f"rate={rate}&tuning=Drop%20D&string=0", plucked)  # only the 6th string
    assert status == 200 and answer["reading"]["string"] == 0 and answer["reading"]["heard"] == "A2"
    assert answer["reading"]["advice"] == "tune down ↓ (7 semitones sharp)"
    assert tune_request(server, f"rate={rate}&tuning=Standard", bytes(len(plucked))) == (200, {"reading": None})

    assert tune_request(server, f"rate={rate}&tuning=Standard", plucked, key="guess")[0] == 403
    assert tune_request(server, f"rate={rate}&tuning=Banjo", plucked)[0] == 404
    assert tune_request(server, "tuning=Standard", plucked)[0] == 400  # at what rate?
    assert tune_request(server, f"rate={rate}&tuning=Standard&string=6", plucked)[0] == 400
    assert tune_request(server, f"rate={rate}&tuning=Standard&string=low", plucked)[0] == 400
    assert tune_request(server, f"rate={rate}&tuning=Standard", plucked[:-1])[0] == 400  # not 16-bit samples


def test_a_page_is_told_when_shed_serve_stops(singing):
    assert sing_request(singing, "/open", key="guess")[0] == 403
    singing.running.open_seconds = 0.05
    assert sing_request(singing, "/open") == (200, {"closed": False})  # still running: it asks again
    singing.running.open_seconds = 30
    answers = []
    asking = threading.Thread(target=lambda: answers.append(sing_request(singing, "/open")))
    asking.start()
    while not singing.running._asking:
        time.sleep(0.01)
    singing.running.close_pages()  # as Ctrl+C does
    asking.join(5)
    assert answers == [(200, {"closed": True})]


def test_a_take_sent_twice_is_kept_once(server, tmp_path):
    take, when = recorded(tmp_path, "sine=frequency=196", 2), datetime.now()
    first, again = upload(server, take, started=when), upload(server, take, started=when)  # its answer was lost
    assert first[0] == again[0] == 200 and first[1]["id"] == again[1]["id"]
    assert len(server.songs.waiting()) == len(server.received) == 1


def test_the_page_shows_the_library(server, tone):
    add_take(server.songs, tone, "Harbor Lights", 2, 7, datetime(2026, 6, 1, 20, 0), LINES)
    headers = {"X-Zong-Key": server.secret}
    assert json.loads(request(server, "GET", "/library", headers=headers)[1]) == {"available": False, "songs": []}
    server.running.marks = config.Config().marks
    assert [s["title"] for s in json.loads(request(server, "GET", "/library", headers=headers)[1])["songs"]] == [
        "Harbor Lights"]
    status, song = request(server, "GET", "/library/song?title=Harbor%20Lights", headers=headers)
    [take] = json.loads(song)["takes"]
    assert status == 200 and take["number"] == 1 and "path" not in take and str(server.songs.root) not in song.decode()
    status, sound = request(server, "GET", "/library/audio?title=Harbor%20Lights&take=1", headers=headers)
    assert status == 200 and sound == server.songs.songs()["Harbor Lights"][0].read_bytes()
    file = server.songs.songs()["Harbor Lights"][0].name
    assert request(server, "GET", f"/library/audio?title=Harbor%20Lights&file={file}&take=9", headers=headers)[1] == sound
    assert request(server, "GET", "/library/audio?title=Harbor%20Lights&file=gone.mp3&take=1", headers=headers)[0] == 404
    for asked in ("song?title=..", "song?title=Nothing", "audio?title=Harbor%20Lights&take=2",
                  "audio?title=Harbor%20Lights&take=0", "audio?title=..%2F..&take=1"):
        assert request(server, "GET", f"/library/{asked}", headers=headers)[0] == 404
    for path in ("/library", "/library/song?title=Harbor%20Lights", "/library/audio?title=Harbor%20Lights&take=1"):
        assert request(server, "GET", path)[0] == 403
    assert request(server, "GET", "/icon.png")[1].startswith(b"\x89PNG")


def app_sends(server, body, sent_as="a1b2", **more):
    started = str(int(datetime(2026, 9, 3, 21, 5).timestamp() * 1000))  # long ago: the phone kept it since
    return request(server, "POST", "/takes", body, {"X-Zong-Key": server.secret, "Content-Type": "audio/wav",
                                                    "X-Recorded-At": started, "X-Sent-As": sent_as, **more})


def became(server, sent_as):
    return json.loads(request(server, "GET", f"/takes/sent?as={sent_as}", headers={"X-Zong-Key": server.secret})[1])["take"]


def test_a_take_from_the_app_keeps_its_id_its_song_and_when_it_was_recorded(server, tmp_path):
    add_take(server.songs, recording(tmp_path, "x.wav"), "Été Indien", 0, 20, datetime(2026, 9, 1), ["la la"])
    assert became(server, "a1b2") is None
    song = recording(tmp_path, "take.wav").read_bytes()
    assert app_sends(server, song, **{"X-Song": "%C3%89t%C3%A9%20Indien", "X-Sung-Along": "yes"})[0] == 200
    raw, = server.songs.waiting()
    assert raw.name.startswith("2026-09-03_21-05-00")
    assert server.songs.noted(raw) == Note("Été Indien", True, "a1b2")
    assert app_sends(server, song)[0] == 200 and server.songs.waiting() == [raw]  # sent again: it isn't kept twice
    assert became(server, "a1b2")["song"] == "Été Indien"


def test_the_app_finds_out_what_became_of_a_take_after_a_restart(server, tmp_path):
    source = recording(tmp_path, "take.wav")
    raw = server.songs.raw_path(datetime(2026, 9, 3))
    shutil.copy(source, raw)
    server.songs.note(raw, Note(sent_as="c3"))
    assert became(server, "c3") == {"id": raw.name, "status": "kept"}
    add_take(server.songs, source, "Harbor Lights", 0, 20, datetime(2026, 9, 1), ["la la"])
    add_take(server.songs, source, "Harbor Lights", 0, 20, datetime(2026, 9, 3), ["la la"], note=server.songs.noted(raw))
    server.songs.forget(raw)
    assert became(server, "c3") == {"status": "filed", "result": {"song": "Harbor Lights", "take": 2}}


def test_the_qr_code_says_which_mac_it_is(tmp_path, monkeypatch):
    cert, _, _ = phone.credentials(tmp_path / "phone")
    monkeypatch.setattr(phone, "name", lambda: "mac.local")
    link, more = phone.code("https://192.168.1.2:8765/?key=k", cert).split("#")
    assert link == "https://192.168.1.2:8765/?key=k" and re.fullmatch(r"mac=mac\.local&certificate=[0-9a-f]{64}", more)


def test_the_app_deletes_takes_of_the_library_and_those_it_sent(server, tmp_path, trashed):
    key = {"X-Zong-Key": server.secret}
    raw = server.songs.raw_path(datetime(2026, 1, 1, 12, 0))
    raw.write_bytes(b"sound")
    server.songs.note(raw, Note(sent_as="abc"))
    delete = lambda path, **asked: request(server, "POST", path, json.dumps(asked).encode(), key)[0]
    assert delete("/takes/delete") == 400 and delete("/takes/delete", **{"as": "other"}) == 404
    assert delete("/takes/delete", **{"as": "abc"}) == 200 and not server.songs.waiting()
    folder = server.songs.root / "Harbor Lights"
    folder.mkdir()
    take = folder / "2026-01-01_12-00-00.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1", str(take)], check=True)
    assert delete("/library/delete", title="Harbor Lights", file="../x.mp3") == 404 and take.exists()
    assert delete("/library/delete", title="Harbor Lights", file=take.name) == 200 and not take.exists()
    assert {p.name for p in trashed.iterdir()} == {raw.name, take.name}


def test_where_takes_are_on_this_mac_is_kept_from_the_phone(server):
    server.session.add(server.songs.raw_path(datetime(2026, 1, 1, 12, 0)), datetime(2026, 1, 1, 12, 0), 9, "question")
    status, answer = request(server, "GET", "/takes", headers={"X-Zong-Key": server.secret})
    assert status == 200 and str(server.songs.root) not in answer.decode()


def heard_there(lines, **metrics):
    """What the app sends of a take it sorted."""
    return {"start": 1.0, "end": 21.0, "melody": json.loads(sing_of(lines).to_json()),
            "genius_id": 7, "artist": "The Originals",
            "metrics": {"version": 2, "pitch_cents": 20.0, "tempo_spread": 0.02, "pitch_lean_cents": -3.0, **metrics}}


def sing_of(lines):
    from zong.melody import Melody

    return Melody(lines, [("la", 1.0, 1.5, 0)], [(1.0, 1.5, 3.0)], None)


@pytest.mark.parametrize("named, song", [("Harbor%20Lights", "Harbor Lights"), ("Gravel%20Road", "Gravel Road"), (None, None)])
def test_a_take_the_app_sorted_is_only_filed(server, tmp_path, monkeypatch, named, song):
    from zong import isolate

    monkeypatch.setattr(isolate, "separate", lambda *args, **kwargs: pytest.fail("it was listened to again"))
    add_take(server.songs, recording(tmp_path, "x.wav"), "Harbor Lights", 0, 20, datetime(2026, 9, 1), ["la la"])
    heard = json.dumps(heard_there(["la la la"])).encode()
    more = {"X-Song": named} if named else {}
    assert app_sends(server, heard + recording(tmp_path, "take.wav").read_bytes(), **{"X-Heard": str(len(heard))}, **more)[0] == 200
    raw, = server.songs.waiting()
    filing.file_sent(raw, server.songs, config.Config(), server.session, None, cli.terminal)

    [take] = server.session.takes()
    assert take["status"] == "filed", take
    path = server.songs.songs()[song][-1] if song else server.songs.unsorted()[0]
    filed = server.songs.take(path, song or "")
    assert (filed.transcript, filed.sent_as, filed.metrics.pitch_cents, filed.genius_id, filed.artist) == (
        "la la la", "a1b2", 20.0, 7, "The Originals")
    assert abs(len(audio.load(path)) / audio.SAMPLE_RATE - 20) < 0.2  # the part played


def test_what_the_app_heard_must_make_sense(server, tmp_path):
    take = recording(tmp_path, "take.wav").read_bytes()
    for size in ("x", "-1", "4", str(len(take) + 9)):
        assert app_sends(server, b"{}  " + take, **{"X-Heard": size})[0] == 400
    assert server.songs.waiting() == []


def test_the_app_gets_what_songs_are_recognized_by(server, tmp_path):
    from zong.rating import DEFAULTS

    server.running.marks = lambda: DEFAULTS

    def known(title):
        return json.loads(request(server, "GET", f"/library/known?title={title}", headers={"X-Zong-Key": server.secret})[1])

    source = recording(tmp_path, "x.wav")
    add_take(server.songs, source, "Harbor Lights", 0, 20, datetime(2026, 9, 1), ["la la", "lo"])
    assert known("Harbor%20Lights") == {"heard": ["la la\nlo"], "genius_id": None, "artist": None, "octaves": 0}
    server.songs.add_song("Gravel Road")
    server.songs.set_original("Gravel Road", sing_of(["dust on the wheel"]), "original.mp3")
    assert known("Gravel%20Road")["heard"] == []  # its original's words come with it
    original = json.loads(request(server, "GET", "/library/original?title=Gravel%20Road", headers={"X-Zong-Key": server.secret})[1])
    assert original["file"] == "original.mp3" and original["melody"]["words"] == [["la", 1.0, 1.5, 0]]


def test_the_app_gives_and_removes_a_songs_original(server, tmp_path):
    key = {"X-Zong-Key": server.secret}
    told = []
    server.running.changed = lambda: told.append(True)
    sound = recording(tmp_path, "part.ogg").read_bytes()
    kept = {"file": "https://youtu.be/x", "title": "Gravel Road (Official Audio)", "added": "2026-12-25T10:00",
            "melody": json.loads(sing_of(["dust on the wheel"]).to_json()), "contour": [None, 1.5]}

    def give(data, song="Gravel%20Road", parts=None):
        body = json.dumps(data).encode()
        lengths = parts or f"{len(body)},{len(sound)},{len(sound)}"
        return request(server, "POST", "/library/original", body + sound * 2, key | {"X-Song": song, "X-Artist": "The%20Larks", "X-Parts": lengths})[0]

    assert request(server, "POST", "/library/original", b"x", {"X-Parts": "1,0,0"})[0] == 403
    assert give(kept, parts="1,2") == 400
    assert give({**kept, "melody": None}) == 422
    assert give(kept, song="..") == 422 and not told
    assert give(kept) == 200 and told
    assert server.songs.original_data("Gravel Road") == kept
    assert server.songs.artist("Gravel Road") == "The Larks"
    assert (server.songs.root / "Gravel Road" / ".reference-voice.mp3").stat().st_size > 1000

    delete = lambda: request(server, "POST", "/library/original/delete", json.dumps({"title": "Gravel Road"}), key | {"Content-Type": "application/json"})[0]
    assert delete() == 200
    assert server.songs.original_data("Gravel Road") is None
    assert delete() == 404


def test_the_app_and_the_mac_share_settings(server, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PATH", tmp_path / "config" / "zong" / "config.toml")
    key = {"X-Zong-Key": server.secret}
    assert request(server, "GET", "/settings", headers=key)[0] == 404  # nothing to share
    server.running.settings = config.Config(library=str(tmp_path / "lib"), genius_token="abc")
    config.save(server.running.settings)
    shared = json.loads(request(server, "GET", "/settings", headers=key)[1])
    assert shared["genius_token"] == "abc" and shared["pitch_weight_percent"] == 60 and "library" not in shared
    assert request(server, "GET", "/settings")[0] == 403

    assert request(server, "POST", "/settings", b'{"pitch_weight_percent": 70, "genius_token": null}', key)[0] == 200
    assert (server.running.settings.pitch_weight_percent, config.load().pitch_weight_percent, config.load().genius_token) == (70, 70, None)
    for wrong in (b'{"library": "/"}', b'{"pitch_weight_percent": 170}', b'{"pitch_best_cents": "x"}', b"[]", b'{"pitch_best_cents": null}'):
        assert request(server, "POST", "/settings", wrong, key)[0] == 400
    assert config.load().library == str(tmp_path / "lib") and config.load().pitch_weight_percent == 70


def test_the_app_has_a_take_that_couldnt_be_filed_filed_again(server, tone, monkeypatch):
    key = {"X-Zong-Key": server.secret}
    raw = server.songs.raw_path(datetime(2026, 1, 1, 12, 0))
    shutil.copy(tone, raw)
    server.songs.note(raw, Note(sent_as="abc"))
    again = lambda sent_as: request(server, "POST", "/takes/again", json.dumps({"as": sent_as}).encode(), key)[0]
    received = []
    monkeypatch.setattr(server.running, "filing", True)
    monkeypatch.setattr(server.running, "received", lambda *what: received.append(what[0]))
    assert again("other") == 404 and not received
    server.session.add(raw, datetime(2026, 1, 1, 12, 0), 9, "failed")
    server.session.update(raw.name, error="no")
    assert again("abc") == 200 and received == [raw]
    take, = server.session.takes()
    assert take["status"] == "waiting" and take["sent_as"] == "abc" and "error" not in take
    assert again("abc") == 200 and received == [raw]  # it's to be already


@pytest.mark.parametrize("path", ["/takes", "/takes/sent?as=a", "/sing/songs", "/replay", "/settings", "/library", "/open", "/tune", "/other"])
def test_nothing_is_answered_without_the_key(server, path):
    assert request(server, "GET", path)[0] == 403 and request(server, "GET", f"{path}?key={server.secret}")[0] == 403
