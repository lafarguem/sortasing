"""Recording from your phone (`zong serve`): a page on your Wi-Fi that records, and sends each take here.

Phone browsers only let a page use the microphone over HTTPS, so the page is served with a certificate of
Zong's own, made the first time: your phone warns that it doesn't know it, and you go on anyway. The link
carries a secret, so that nobody else on the network can send takes. The takes join those waiting to be filed,
as with `zong rec --later`, and the page follows them (a Session) as they're filed: asking which song one is,
when that isn't clear, then showing how it rated.

The page can also play a song's original to sing along to (along.Session): it gets the recording and its
melody, sends what its microphone hears as fast as answers come back (some 15 times a second), and draws the
pitches read. Connections are kept open between requests, or each would start with a new handshake.

It can replay a take over its song's melody too (replay.Session): it gets the songs and their takes, then what to
draw of the one picked, and the take itself.

It shows your library (shelf.py): each song's takes, how they rated and how they've gone, to play or replay.

The app for Android does all that without the page: it sends its takes, whenever this Mac is there, and gets the songs
with their originals. It calls each take by an id of its own (X-Sent-As), kept with the take, so that it's
never filed twice, and that the app can tell what became of it (/takes/sent). Away from this Mac, it sorts them itself: they
come with what it heard in them, and are only filed. It reads the link's QR code too, which
also says which certificate is this Mac's (code()).

And it can tune a guitar, as `zong tune` does (tuner.py): it gets the tunings, and sends the latest 0.4 s its
microphone heard, over and over, each answered with the string it's taken for and how far from it. Nothing is kept
here between two of them: the page can come and go.
"""

import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import socket
import socketserver
import ssl
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

import numpy as np

from zong import audio, config, files, tuner, zong_core
from zong.config import Config
from zong.library import UNSORTED, Library, Note, raw_time
from zong.page import page

if TYPE_CHECKING:
    from zong.along import Session as Singing
    from zong.replay import Session as Replaying

PORT = 8765
MAX_UPLOAD_BYTES = 1 << 30  # about 9 hours, at the bitrate the page records at
MAX_AUDIO_BYTES = 1 << 20  # of the microphone's sound in one piece, singing along: 10 s at 48 kHz
MAX_ORIGINAL_BYTES = 256 << 20  # of a song's original set in the app
MAX_HEARD_BYTES = 16 << 20  # of what the app heard in a take it sorted
_KEY_HEADER = "X-Zong-Key"
WINDOW = "tauri://localhost"  # where the desktop app's window is from
_SUFFIXES = {"audio/webm": ".webm", "audio/ogg": ".ogg", "audio/mp4": ".m4a", "audio/aac": ".aac",
             "audio/mpeg": ".mp3", "audio/wav": ".wav", "audio/x-wav": ".wav"}


class Rejected(Exception):
    """A take that isn't kept: why, for the phone to say."""


class Woken(Exception):
    """Something else came before an answer did (Session.wake())."""


class Session:
    """The takes the phone has sent since `zong serve` started, as its page shows them. Each has a "status":
    "kept" (to be filed later, by `zong add`), "waiting" (to be filed here), "filing", "question" (which song it is,
    with "options"), "filed" (with a "result") or "failed" (with an "error"). Kept in memory only."""

    waits = "It waits on your Mac, to be filed with zong add"  # what's said of a take that couldn't be filed

    def __init__(self):
        self._takes: dict[str, dict] = {}
        self._answers: dict[str, dict] = {}
        self._changed = threading.Condition()
        self._stopped = False
        self._woken = False

    def add(self, raw: Path, started: datetime, seconds: float, status: str, song: str | None = None) -> str:
        """`song`: the one it's of, when that's known already."""
        with self._changed:
            self._takes[raw.name] = {"id": raw.name, "started": started.isoformat(timespec="seconds"),
                                     "seconds": round(seconds, 2), "status": status, "path": str(raw), **({"song": song} if song else {})}
        return raw.name

    def update(self, take: str, **fields) -> None:
        """Set these fields of the take (None removes one)."""
        with self._changed:
            entry = self._takes[take]
            if "status" in fields:
                entry.pop("progress", None)
            for name, value in fields.items():
                if value is None:
                    entry.pop(name, None)
                else:
                    entry[name] = value

    def progress(self, take: str, share: float) -> None:
        """How much of filing it is done, from 0 to 1: its "progress", as long as it's "filing"."""
        with self._changed:
            if self.status(take) == "filing":
                self._takes[take]["progress"] = round(share, 3)

    def remove(self, take: str) -> None:
        with self._changed:
            self._takes.pop(take, None)

    def status(self, take: str) -> str | None:
        with self._changed:
            return self._takes[take]["status"] if take in self._takes else None

    def drop(self, take: str) -> None:
        """It isn't wanted any more, while it's being filed, or about to be: it's gone from takes(), and the Filer
        gets rid of it as soon as it sees that (dropped())."""
        self.update(take, dropped=True)

    def dropped(self, take: str) -> bool:
        with self._changed:
            return "dropped" in self._takes.get(take, {})

    def forget(self, path: Path) -> None:
        """Removes the take whose recording that was."""
        for take in self.takes():
            if take.get("path") == str(path):
                self.remove(take["id"])

    def ask(self, take: str, options: list[str]) -> dict | None:
        """Which song the take is, as answered on the phone: {"option": index}, {"name": typed} or {"unsorted":
        True}, {"delete": True}, or for a take that's "optional" {"skip": True}. Waits for the answer; None if `zong serve` stops
        first. Raises Woken if wake() is called first: it stays asked, and asking again gives the answer that came meanwhile."""
        with self._changed:
            if take not in self._answers:
                self.update(take, status="question", options=options)
            while take not in self._answers and not self._stopped and not self._woken:
                self._changed.wait()
            self._woken = False
            if take not in self._answers and not self._stopped:
                raise Woken
            answer = self._answers.pop(take, None)
        if answer != {"delete": True}:
            self.update(take, status="filing", options=None)
        return answer

    def answer(self, take: str, answer: dict) -> bool:
        """Whether it was waiting for one."""
        with self._changed:
            entry = self._takes.get(take)
            if not entry or entry["status"] != "question" or not (
                    _valid(answer, len(entry["options"])) or answer == {"delete": True} or (entry.get("optional") and answer == {"skip": True})):
                return False
            self._answers[take] = answer
            # The Filer may be at another one: what's asked is over all the same.
            self.update(take, status="waiting", options=None)
            self._changed.notify_all()
            return True

    def wake(self) -> None:
        """There's something else to do than wait for an answer (ask())."""
        with self._changed:
            self._woken = True
            self._changed.notify_all()

    def stop(self) -> None:
        with self._changed:
            self._stopped = True
            self._changed.notify_all()

    def takes(self) -> list[dict]:
        """With the "path" of each one's recording: that's for this Mac alone (_shared())."""
        with self._changed:
            return [json.loads(json.dumps(entry)) for entry in self._takes.values() if "dropped" not in entry]  # copies


def discard(session: Session, songs: Library, take: str) -> None:
    """Deletes a take of the session that isn't filed yet, whatever's being done with it. The recording goes in the
    Trash (OSError if it can't), but for one you already had, which is left where it is."""
    status, raw = session.status(take), songs.incoming / take
    if status == "question" and session.answer(take, {"delete": True}):
        return
    if raw.exists():
        try:
            songs.discard(raw)
        except OSError:
            if raw.exists():
                raise  # else the Filer just took it
            return session.drop(take)
        session.remove(take)
    elif status in ("waiting", "filing", "unsure", "question"):
        session.drop(take)
    else:
        session.remove(take)


def _shared(take: dict) -> dict:
    """A take as the phone is told of it: without where it is on this Mac."""
    return {name: value for name, value in take.items() if name != "path"}


def _valid(answer, options: int) -> bool:
    if not isinstance(answer, dict) or len(answer) != 1:
        return False
    (kind, value), = answer.items()
    return ((kind == "option" and isinstance(value, int) and not isinstance(value, bool) and 0 <= value < options)
            or (kind == "name" and isinstance(value, str) and 0 < len(value.strip()) <= 200)
            or (kind == "unsorted" and value is True))


def name() -> str | None:
    """This Mac's name on its local networks, which stays the same when its address doesn't."""
    try:
        said = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return f"{said.strip()}.local" if said.strip() else None


def addresses() -> list[str]:
    """This Mac's addresses on its local networks (Wi-Fi, Ethernet), the one it uses the most first. A VPN's
    address is left out: though the Mac sends everything through it, the phone isn't on the VPN."""
    try:
        listing = subprocess.run(["ifconfig"], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        listing = ""
    found, interface = [], ""
    for line in listing.splitlines():
        if line[:1].strip():  # "en0: flags=…" starts an interface; its addresses follow, indented
            interface = line.split(":", 1)[0]
        elif re.fullmatch(r"en\d+", interface) and (inet := re.match(r"\s+inet (\S+)", line)):
            ip = ipaddress.ip_address(inet[1])
            if ip.is_private and not ip.is_link_local:
                found.append(inet[1])
    used = _address_used()
    return sorted(found, key=lambda a: a != used) or [used]


def _address_used() -> str:
    """The address of the network the Mac sends its traffic through (a VPN's, if one is on)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))  # nothing is sent: it only picks the network the Mac would use
            return probe.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def credentials(folder: Path) -> tuple[Path, Path, str]:
    """The certificate and private key the page is served with, and the secret its link carries. Made the first
    time and kept, so that a link bookmarked on the phone keeps working."""
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    cert, key, secret = folder / "cert.pem", folder / "key.pem", folder / "secret"
    if not (cert.exists() and key.exists()):
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "3650",
                        "-subj", "/CN=Zong", "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
        key.chmod(0o600)
    if not secret.exists():
        files.replace_text(secret, secrets.token_urlsafe(16), mode=0o600)
    return cert, key, secret.read_text().strip()


def code(link: str, certificate: Path) -> str:
    """The link as its QR code has it: after the "#", which a browser keeps to itself, what the app for Android needs to
    know this Mac by, wherever it is on the network: its name, and its certificate's fingerprint."""
    digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert(certificate.read_text())).hexdigest()
    return f"{link}#{urlencode({'mac': name() or '', 'certificate': digest})}"


class Server(ThreadingHTTPServer):
    """The page, and the takes it sends: `received(raw, seconds, waiting)` is told of each one kept. With `sing`,
    the page can sing along to a song too; with `replay`, replay a take over its song's melody. Without a certificate,
    it's for this Mac alone, over plain HTTP: it answers the desktop app's window, which has those as views of its own."""

    daemon_threads = True

    def __init__(self, songs: Library, secret: str, cert: Path | None, key: Path | None, port: int,
                 received: Callable[[Path, float, int], None], session: Session | None = None, filing: bool = False,
                 max_bytes: int = MAX_UPLOAD_BYTES, sing: "Singing | None" = None,
                 replay: "Replaying | None" = None, marks: "Callable[[], zong_core.Marks] | None" = None,
                 from_app: bool = False, changed: Callable[[], None] = lambda: None,
                 settings: Config | None = None):
        super().__init__(("0.0.0.0" if cert else "127.0.0.1", port), _Handler)
        if cert:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key)
            # The handshake happens in each request's own thread: a phone that stops at the certificate warning
            # mustn't hold up the others.
            self.socket = context.wrap_socket(self.socket, server_side=True, do_handshake_on_connect=False)
        self.songs, self.secret, self.received, self.max_bytes = songs, secret, received, max_bytes
        self.session, self.filing = session or Session(), filing  # filing: they're filed here as they come
        self.sing, self.replay = sing, replay
        self.marks = marks  # what takes are rated by: with it, the page shows the library
        self.window = cert is None
        self.from_app = from_app  # the desktop app puts this up, not `zong serve`: the page says so
        self.changed = changed  # told once the library or the settings were, from the phone
        self.settings = settings  # those the phone app shares
        self._sent: dict[str, tuple[str, float]] = {}  # when each take was recorded, as sent -> its id, its length
        self._naming = threading.Lock()
        self.open_seconds = 25.0  # how long a page's question whether this still runs is left unanswered (/open)
        self._closing, self._asking, self._count = threading.Event(), 0, threading.Lock()

    def closed(self) -> bool:
        """Waits for close_pages(), up to open_seconds: whether it was called. A page keeps asking (/open), so
        it's told as soon as `zong serve` stops, without asking every second."""
        with self._count:
            self._asking += 1
        try:
            return self._closing.wait(self.open_seconds)
        finally:
            with self._count:
                self._asking -= 1

    def close_pages(self, seconds: float = 1.0) -> None:
        """Tells the pages that are open that this is stopping, and gives the answers that long to leave."""
        self._closing.set()
        until = time.monotonic() + seconds
        while self._asking and time.monotonic() < until:
            time.sleep(0.02)
        time.sleep(0.05)  # the last answer, written after it's counted out

    def server_bind(self) -> None:
        # HTTPServer's own also looks this Mac's name up on the network (socket.getfqdn), which nothing here needs,
        # and which can take half a minute on a network where such lookups time out.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = str(self.server_address[0]), self.server_address[1]

    def handle_error(self, request, client_address) -> None:
        pass  # a phone that went away, or refused the certificate: nothing to do about it here

    def received_before(self, recorded_at: str | None, body, length: int) -> tuple[str, float] | None:
        """The take this is, if the phone sent it already, and only missed the answer: it isn't filed twice."""
        if not recorded_at or (before := self._sent.get(recorded_at)) is None:
            return None
        _pass_over(body, length)
        return before

    def sent(self, recorded_at: str | None, take: str, seconds: float) -> None:
        if recorded_at:
            self._sent[recorded_at] = take, seconds

    def became(self, sent_as: str) -> dict | None:
        """What became of a take the app sent: as the session has it, or once it's filed, its "song" and which "take" of
        it. None if it isn't here (never came, or was deleted)."""
        for take in self.session.takes():
            if take.get("sent_as") == sent_as:
                return _shared(take)
        for raw in self.songs.waiting():
            if self.songs.noted(raw).sent_as == sent_as:
                return {"id": raw.name, "status": "kept"}
        if (found := self.songs.sent(sent_as)) is None:
            return None
        song, number, _ = found
        return {"status": "filed", "result": {"song": song or UNSORTED, "take": number}}

    def delete(self, title: str | None, file: str) -> bool:
        """Puts a take of a song (or an unsorted one) in the Trash. Whether it was there."""
        path = self.songs.delete_take(title, file)
        if path is None:
            return False
        self.session.forget(path)
        self.changed()
        return True

    def delete_sent(self, sent_as: str) -> bool:
        """The same for a take the app sent, wherever it is by now."""
        take = next((take for take in self.session.takes() if take.get("sent_as") == sent_as), None)
        if take and take["status"] != "filed":
            discard(self.session, self.songs, take["id"])
            return True
        if found := self.songs.sent(sent_as):
            return self.delete(found[0], found[2].name)
        for raw in self.songs.waiting():
            if self.songs.noted(raw).sent_as == sent_as:
                self.songs.discard(raw)
                return True
        return False

    def again(self, sent_as: str) -> bool:
        """Has a take the app sent, which couldn't be filed, filed once more. Whether it's here, waiting."""
        for raw in self.songs.waiting():
            if (note := self.songs.noted(raw)).sent_as == sent_as:
                break
        else:
            return False
        if self.session.status(raw.name) in ("failed", "kept", None):
            started, seconds = raw_time(raw), audio.seconds(raw)
            take = self.session.add(raw, started, seconds, "waiting" if self.filing else "kept", note.song)
            self.session.update(take, sent_as=sent_as)
            self.received(raw, seconds, len(self.songs.waiting()))
        return True

    def receive(self, body, length: int, suffix: str, started: datetime, note: Note = Note()) -> tuple[str, float, int]:
        """Keep an upload among the takes waiting to be filed, as a wav: its id in the session, its length (s), and
        how many are waiting. Raises Rejected if it isn't worth keeping."""
        upload = self.songs.incoming / f".upload-{secrets.token_hex(4)}{suffix}"
        try:
            with upload.open("wb") as f:
                left = length
                while left:
                    if not (chunk := body.read(min(left, 1 << 20))):
                        raise Rejected("the upload was cut off")
                    f.write(chunk)
                    left -= len(chunk)
            try:
                samples = audio.load(upload)
            except audio.AudioError:
                raise Rejected("it isn't audio that can be read") from None
            if samples.size == 0 or abs(samples).max() < 1e-4:
                raise Rejected("the recording is silent: let the page use the microphone")
            with self._naming:
                raw = self.songs.raw_path(started)
                recording = raw.with_suffix(".recording")
                recording.touch()  # the name is taken
            try:
                with audio.held(recording):
                    audio.to_wav(upload, recording)
            except BaseException:
                recording.unlink(missing_ok=True)
                raise
            if note != Note():
                self.songs.note(raw, note)
            recording.rename(raw)
        finally:
            upload.unlink(missing_ok=True)
        seconds, waiting = len(samples) / audio.SAMPLE_RATE, len(self.songs.waiting())
        take = self.session.add(raw, started, seconds, "waiting" if self.filing else "kept", note.song)
        if note.sent_as:
            self.session.update(take, sent_as=note.sent_as)
        self.received(raw, seconds, waiting)
        return take, seconds, waiting


def _pass_over(body, length: int) -> None:
    while length and (chunk := body.read(min(length, 1 << 20))):
        length -= len(chunk)


def _started(header: str | None) -> datetime:
    """When the phone says the recording started (ms since 1970), unless its clock is clearly off."""
    now = datetime.now()
    try:
        when = datetime.fromtimestamp(int(header) / 1000)
    except (TypeError, ValueError, OverflowError, OSError):
        return now
    return when if abs((now - when).total_seconds()) < 24 * 3600 else now


def _recorded(header: str | None) -> datetime:
    """As _started(), for the app: it may have kept the take for days before this Mac was there."""
    try:
        return min(datetime.fromtimestamp(int(header) / 1000), datetime.now())
    except (TypeError, ValueError, OverflowError, OSError):
        return datetime.now()


class _Handler(BaseHTTPRequestHandler):
    server: Server
    protocol_version = "HTTP/1.1"  # the connection stays open for the next request
    timeout = 120  # a connection left open and silent that long is closed

    def log_message(self, format, *args) -> None:
        pass

    def _allowed(self, key: str | None) -> bool:
        return key is not None and hmac.compare_digest(key.encode(), self.server.secret.encode())

    def _reply(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if self.server.window:
            self.send_header("Access-Control-Allow-Origin", WINDOW)
            self.send_header("Access-Control-Allow-Headers", f"{_KEY_HEADER}, Content-Type")
            self.send_header("Access-Control-Max-Age", "86400")
        if status >= 400:  # what was sent with the request may not have been read: the next one starts afresh
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, **answer) -> None:
        self._reply(status, "application/json", json.dumps(answer).encode())

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        if url.path == "/icon.png":  # for the home screen, which asks for it without the key
            return self._reply(200, "image/png", resources.files("zong").joinpath("phone.png").read_bytes())
        if url.path == "/":
            return self._page(parse_qs(url.query).get("key", [None])[0])
        if not self._allowed(self.headers.get(_KEY_HEADER)):  # whatever it's for, from here on
            return self._json(403, error="this isn't the link `zong serve` shows")
        if url.path == "/takes":
            return self._json(200, takes=[_shared(take) for take in self.server.session.takes()], filing=self.server.filing)
        if url.path == "/takes/sent":
            return self._json(200, take=self.server.became(parse_qs(url.query).get("as", [""])[0]))
        if url.path.startswith("/sing"):
            return self._sing_get(url.path, parse_qs(url.query))
        if url.path.startswith("/replay"):
            return self._replay(url.path, parse_qs(url.query))
        if url.path == "/settings":
            if self.server.settings is None:
                return self._json(404, error="not found")
            return self._json(200, **{name: getattr(self.server.settings, name) for name in config.SHARED})
        if url.path.startswith("/library"):
            return self._library(url.path, parse_qs(url.query))
        if url.path == "/open":
            return self._json(200, closed=self.server.closed())
        if url.path == "/tune":
            return self._json(200, tunings=[{"name": t.name, "strings": t.strings} for t in tuner.TUNINGS],
                              seconds=tuner.LISTEN_SECONDS, inTune=tuner.IN_TUNE_CENTS, near=tuner.NEAR_CENTS)
        self._json(404, error="not found")

    def _page(self, key: str | None) -> None:
        """The page itself: its key is in the link."""
        if not self._allowed(key):
            return self._reply(403, "text/plain; charset=utf-8",
                               b"Open the link `zong serve` shows (or scan its QR code).")
        self._reply(200, "text/html; charset=utf-8", page('data-from="app"' if self.server.from_app else ""))

    def do_OPTIONS(self) -> None:
        """A browser asks first whether a page that's from elsewhere may: only the desktop app's window may."""
        self._reply(204, "text/plain", b"")

    def do_POST(self) -> None:
        url = urlsplit(self.path)
        path = url.path
        if not self._allowed(self.headers.get(_KEY_HEADER)):
            return self._json(403, error="this isn't the link `zong serve` shows")
        if (answered := re.fullmatch(r"/takes/([^/]+)/answer", path)):
            return self._answer(answered[1])
        if path.startswith("/sing"):
            return self._sing(path)
        if path == "/tune/audio":
            return self._tune(parse_qs(url.query))
        if path in ("/takes/delete", "/takes/again", "/library/delete"):
            return self._do_to_take(path)
        if path == "/library/original":
            return self._original()
        if path == "/library/original/delete":
            return self._drop_original()
        if path == "/settings" and self.server.settings:
            return self._change()
        if path != "/takes":
            return self._json(404, error="not found")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if not 0 < length <= self.server.max_bytes:
            return self._json(413 if length else 411, error="the recording is too long" if length else "nothing was sent")
        recorded_at = self.headers.get("X-Recorded-At")
        sent_as, song = self.headers.get("X-Sent-As"), unquote(self.headers.get("X-Song", ""))
        if sent_as and (take := self.server.became(sent_as)):  # it only missed the answer
            _pass_over(self.rfile, length)
            return self._json(200, take=take)
        try:
            heard, length = self._heard(length)
        except ValueError:
            return self._json(400, error="what was heard in it can't be read")
        note = Note(song or None, self.headers.get("X-Sung-Along") == "yes", sent_as, heard)
        if before := self.server.received_before(recorded_at, self.rfile, length):
            return self._json(200, id=before[0], seconds=before[1], waiting=len(self.server.songs.waiting()))
        try:
            take, seconds, waiting = self.server.receive(self.rfile, length,
                                                         _SUFFIXES.get(self.headers.get_content_type(), ""),
                                                         _started(recorded_at) if not sent_as else _recorded(recorded_at),
                                                         note)
        except Rejected as e:
            return self._json(422, error=str(e))
        self.server.sent(recorded_at, take, seconds)
        self._json(200, id=take, seconds=seconds, waiting=waiting)

    def _heard(self, length: int) -> tuple[dict | None, int]:
        """What the app heard in the take it sends, which comes first (X-Heard says how much of what's sent that is), if it
        sorted it itself; and how much is left. ValueError if it can't be read: it's all passed over then."""
        given = self.headers.get("X-Heard", "0")
        size = int(given) if given.isascii() and given.isdigit() and len(given) < 10 else length
        try:
            if size >= min(length, MAX_HEARD_BYTES):
                raise ValueError
            text, length = self.rfile.read(size), length - size
            heard = json.loads(text) if size else None
            if heard is not None and not (isinstance(heard, dict) and {"start", "end", "metrics", "melody"} <= heard.keys()):
                raise ValueError
        except ValueError:
            _pass_over(self.rfile, length)
            raise
        return heard, length

    def _body(self, limit: int) -> bytes | None:
        """What was sent, unless it's nothing or more than `limit` bytes."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        return self.rfile.read(length) if 0 < length <= limit else None

    def _sent_json(self):
        try:
            return json.loads(self._body(4096) or b"")
        except ValueError:
            return None

    def _answer(self, take: str) -> None:
        """Which song a take is, from the phone."""
        if not self.server.session.answer(take, self._sent_json()):
            return self._json(409, error="that take isn't waiting for an answer")
        self._json(200, ok=True)

    def _change(self) -> None:
        """Some settings changed in the phone app."""
        asked = self._sent_json()
        try:
            if not isinstance(asked, dict):
                raise ValueError("nothing")
            config.change(self.server.settings, asked)
        except ValueError as error:
            return self._json(400, error=f"these settings make no sense ({error})")
        self.server.changed()
        self._json(200, ok=True)

    def _do_to_take(self, path: str) -> None:
        """Puts a take in the Trash: one the app sent ("as"), or the `file` of the song `title` in the library. Or has one
        it sent filed again."""
        asked = self._sent_json()
        names = ("title", "file") if path == "/library/delete" else ("as",)
        given = [asked.get(name) for name in names] if isinstance(asked, dict) else [None]
        if not all(isinstance(name, str) and name for name in given):
            return self._json(400, error="which take wasn't said")
        try:
            done = {"/takes/delete": self.server.delete_sent, "/takes/again": self.server.again,
                    "/library/delete": self.server.delete}[path](*given)
        except OSError as error:  # the Trash wouldn't have it
            return self._json(500, error=str(error))
        if not done:
            return self._json(404, error="that take isn't there")
        self._json(200, ok=True)

    def _original(self) -> None:
        """A song's original, set in the phone app, for a song it may have added: what's kept of it, then the song without its
        singer, then its singer alone (X-Parts says how long each is)."""
        length = int(given) if (given := self.headers.get("Content-Length", "")).isascii() and given.isdigit() else 0
        parts = [int(part) for part in self.headers.get("X-Parts", "").split(",") if part.isascii() and part.isdigit()]
        if len(parts) != 3 or not 0 < sum(parts) == length <= MAX_ORIGINAL_BYTES:
            _pass_over(self.rfile, min(length, MAX_ORIGINAL_BYTES))
            return self._json(400, error="that isn't a song's original")
        with tempfile.TemporaryDirectory() as folder:
            files = [Path(folder) / name for name in ("original.json", "band", "voice")]
            for file, part in zip(files, parts):
                with file.open("wb") as to:
                    while part and (some := self.rfile.read(min(part, 1 << 18))):
                        to.write(some)
                        part -= len(some)
            try:
                song = self.server.songs.add_song(unquote(self.headers.get("X-Song", "")), unquote(self.headers.get("X-Artist", "")) or None)
                self.server.songs.take_original(song, json.loads(files[0].read_text()), *files[1:])
            except (ValueError, KeyError, TypeError, audio.AudioError) as error:
                return self._json(422, error=str(error))
        self.server.changed()
        self._json(200, title=song)

    def _drop_original(self) -> None:
        asked = self._sent_json()
        title = asked.get("title") if isinstance(asked, dict) else None
        if title not in self.server.songs.songs() or not self.server.songs.remove_original(title):
            return self._json(404, error="that song has no original")
        self.server.changed()
        self._json(200, ok=True)

    def _sing_get(self, path: str, asked: dict) -> None:
        """Singing along from the phone: the songs it can pick (/sing), what its page draws of one (/sing/song),
        and its recording (/sing/audio: `part` is "band" or "voice")."""
        sing = self.server.sing
        if path == "/sing":
            return self._json(200, available=sing is not None, songs=sing.titles if sing else [])
        if sing is None or path not in ("/sing/song", "/sing/audio"):
            return self._json(404, error="not found")
        title = asked.get("title", [""])[0]
        try:
            if path == "/sing/song":
                return self._json(200, **sing.song(title))
            return self._reply(200, "audio/mpeg", sing.audio(title, asked.get("part", [""])[0]))
        except (ValueError, OSError):
            return self._json(404, error="that song has no recording to sing along to")

    def _replay(self, path: str, asked: dict) -> None:
        """Replaying a take from the phone: the songs and takes it can pick (/replay), what its page draws of the
        take numbered `take` (from 1, the oldest) of the song `title` (/replay/take), and that take, as an mp3
        (/replay/audio)."""
        replay = self.server.replay
        if path == "/replay":
            return self._json(200, available=replay is not None, songs=replay.songs() if replay else [])
        number = asked.get("take", [""])[0]
        if replay is None or path not in ("/replay/take", "/replay/audio") or not (
                number.isascii() and number.isdigit() and len(number) < 7):
            return self._json(404, error="not found")
        try:
            take = replay.take(asked.get("title", [""])[0], int(number))
        except ValueError:
            return self._json(404, error="that take isn't there to replay")
        except (audio.AudioError, OSError) as e:
            return self._json(500, error=f"the take couldn't be read ({e})")
        if path == "/replay/take":
            return self._json(200, **take.shown())
        self._reply(200, "audio/mpeg", take.audio)

    def _library(self, path: str, asked: dict) -> None:
        """Your songs (/library), the takes of the one titled `title` (/library/song), and the recording of its
        `take`th, or the one in `file` (/library/audio), as they're filed."""
        from zong import originals, shelf
        from zong.listener import Listener

        songs, marks = self.server.songs, self.server.marks
        if path == "/library":
            return self._json(200, available=marks is not None, songs=[
                {**song, **shelf.changed(songs, song["title"])} for song in shelf.songs(songs, marks())]
                if marks else [])
        title, number = asked.get("title", [""])[0], asked.get("take", [""])[0]
        takes = songs.songs().get(title)
        if marks is None or takes is None:
            return self._json(404, error="that song isn't in your library")
        if path == "/library/known":  # for the app to recognize it, and rate its takes, by itself
            original = songs.original(title)
            return self._json(200, heard=[take.transcript for take in songs.takes_of(title) if take.transcript], genius_id=songs.genius_id(title),
                              artist=songs.artist(title), octaves=originals.octaves(songs, title, original) if original else 0)
        if path == "/library/original" and (original := songs.original_data(title)):
            return self._json(200, **original)
        if path == "/library/song":
            shown = shelf.song(songs, title, marks(), Listener())
            return self._json(200, title=title, lines=shown["lines"], original=shown["original"] and {
                name: shown["original"][name] for name in ("shown", "outdated", "replayed")},
                takes=[_shared(take) for take in shown["takes"]])
        if "file" in asked:  # its number changes once an older one is deleted
            take = next((take for take in takes if take.name == asked["file"][0]), None)
        else:
            take = takes[int(number) - 1] if number.isascii() and number.isdigit() and 1 <= int(number[:7]) <= len(takes) else None
        if path != "/library/audio" or take is None:
            return self._json(404, error="that take isn't there")
        try:
            self._reply(200, *audio.for_phones(take))
        except audio.AudioError as e:
            self._json(500, error=f"the take couldn't be read ({e})")

    def _sing(self, path: str) -> None:
        """Your pitch as you sing along: /sing/start says how fast the microphone samples and for which song,
        /sing/audio brings its sound and answers with the moments read (along.Live.feed()), /sing/stop ends it.
        /sing/record keeps that sound as a take, or what another `microphone` of this Mac hears, until /sing/recorded (or /sing/stop)."""
        sing = self.server.sing
        if sing is None:
            return self._json(404, error="this zong serve has no song to sing along to")
        if path == "/sing/stop":
            sing.stop()
            return self._json(200, ok=True)
        if path in ("/sing/record", "/sing/recorded"):
            from zong.along import Unheard

            asked = self._sent_json()
            microphone = asked.get("microphone") if isinstance(asked, dict) else None
            try:
                done = sing.record(microphone if isinstance(microphone, str) else None) if path == "/sing/record" else sing.finish()
            except Unheard as e:
                return self._json(409, error=str(e))
            if not done:
                return self._json(409, error="nothing is being " + ("sung along to" if path == "/sing/record" else "recorded"))
            return self._json(200, ok=True)
        if path == "/sing/start":
            asked = self._sent_json()
            song, rate = (asked.get("song"), asked.get("rate")) if isinstance(asked, dict) else (None, None)
            if not (isinstance(rate, int) and not isinstance(rate, bool) and 8000 <= rate <= 192_000):
                return self._json(400, error="the page didn't say how fast its microphone samples")
            try:
                sing.start(song, rate)
            except ValueError:
                return self._json(404, error="that song has no recording to sing along to")
            return self._json(200, ok=True)
        if path != "/sing/audio":
            return self._json(404, error="not found")
        if (body := self._body(MAX_AUDIO_BYTES)) is None or len(body) % 2:
            return self._json(400, error="that isn't the page's audio")
        read = sing.hear(np.frombuffer(body, "<i2").astype(np.float32) / 32768)
        if read is None:
            return self._json(409, error="nothing is being sung along to: pick a song")
        self._json(200, read=read)

    def _tune(self, asked: dict) -> None:
        """Tuning a guitar from the phone: the latest its microphone heard, sampled at `rate`, against the strings
        of `tuning`, or only the one numbered `string` (from 0, the lowest). Answers with what the page shows
        (tuner.state()): null when no string is heard."""
        def number(name: str) -> int | None:
            value = asked.get(name, [""])[0]
            return int(value) if value.isascii() and value.isdigit() and len(value) < 7 else None

        body = self._body(MAX_AUDIO_BYTES)  # first: refused before it's all come, the page may not get to read why
        tuning = next((t for t in tuner.TUNINGS if t.name == asked.get("tuning", [""])[0]), None)
        if tuning is None:
            return self._json(404, error="that isn't a known tuning")
        rate, string = number("rate"), number("string")
        if rate is None or not 8000 <= rate <= 192_000:
            return self._json(400, error="the page didn't say how fast its microphone samples")
        if "string" in asked and (string is None or string >= len(tuning.strings)):
            return self._json(400, error="that tuning has no such string")
        if body is None or len(body) % 2:
            return self._json(400, error="that isn't the page's audio")
        sound = np.frombuffer(body, "<i2").astype(np.float32) / 32768
        self._json(200, reading=tuner.state(tuner.read(sound, rate, tuning, string)))
