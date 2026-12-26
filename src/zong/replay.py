"""Replaying a take over its song's melody (`zong replay`): the take plays, the melody of the song's original
recording scrolls by with its words, as when singing along (along.py), and what you sang is drawn over it.

The page is `zong serve`'s (phone.html), whose Replay tab does the same for any take (Session); `zong replay` shows
it with nothing but the take asked for (Server).

Singing along, the recording sets the time. A take has its own: another tempo, an intro of its own, a solo left
out, a chorus sung once more. So the melody is laid along the take first, each moment of the take given the moment
of the original it sings (follow(), in core/src/follow.rs, where all named here is). As nothing is live, the whole take is there to go by:

- Its pitch is read with all of the take around each moment (rating.pitch_track()'s way), not half a second of it.
- The two melodies are laid along each other moment by moment (dynamic time warping): the take may go up to twice
  as fast as the original or half as fast, a note of yours on the same note of the melody (in any octave) costing
  nothing, one FAR semitones off or more the most, and so does singing where the original doesn't, or the other
  way round.
- A melody alone doesn't tell the first verse from the second. The words do: where a few words in a row were heard
  in both (anchors()), the take is drawn there. Every place a run of words is sung in the original counts, so a
  chorus goes to whichever of its times keeps the take going forward.
- The take may leave the original where it is and pick it up elsewhere (a solo left out, a verse sung again), at
  a price (JUMP): what it's worth over some seconds of singing. And the original may wait while the take goes
  on (a longer intro, a break), for next to nothing while nothing is sung: nothing is drawn of it meanwhile.
- A take sung in another key than the one the melody is looked for in would cost the most everywhere, and be laid
  anywhere. So it's first laid in each of the 12 keys, ROUGHLY, and the cheapest is its key; then laid again
  with the melody moved to where the voice sat between two keys, until that's less than LEAN away.

The melody is then drawn as the take goes (along()), in the key of the take's instrument (melody.key(): a capo
moved, the song transposed) and at its tuning, in the octave nearest the voice. When the voice is nowhere near it
there (OTHER_KEY or more away, all through), it's drawn where the voice sings it (drawn_in()).

Tried on 25 takes of 9 songs, by one amateur:
- 12 were sung a semitone and a half or more from the melody as their instrument played it, all through: 8 of
  them a fourth or a fifth away, though the chords were clearly in the original's key (melody.key()'s closeness:
  0.71 to 0.87 there, and nowhere more). Laid where the voice sings (which is why the 12 keys are tried), 38 to
  64% of the moments sung in both were within half a semitone of the original's melody on 10 of them; laid in
  the instrument's key, 13 to 41%, and the words a second or two from their notes.
- Over the 25, 54% of the moments sung in both were within half a semitone (19 to 79%), and a take was followed in
  1 to 7 stretches (2.7 on average).
- Leaving the original at 80 and a moment sung in one only at 0.6 followed the takes in fewer stretches (1.9), but
  laid a chorus sung twice after a solo left out over the solo. At 50, and 0.8 for the take's, it's followed.
- With the original free to wait for 1 (WAIT_START) and a moment sung meanwhile at 0.6, it waited at every
  breath: one take's 150 s were laid on the original's first 60, in 36 stretches.
- On a take of Space Song (four choruses where the original sings two, then six for eight), each of the 20 lines
  came up within a second of where the take's own words were heard.
"""

import json
import socketserver
import threading
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from zong import zong_core
from zong.along import CONTOUR_HOP, packed, shown, sung_lines, unpacked
from zong.page import page

SITS = 0.15  # semitones the voice sits from the melody as drawn, all through, from which it's said


def sung(path: Path, device: str | None = None) -> list[float | None]:
    """A take's pitch all through, as along.contour() gives an original's: read from the take as recorded, where
    RMVPE follows the voice over the instrument (rating.pitch_track()). On the GPU unless `device` says otherwise
    (rmvpe.pitch())."""
    from zong import along, audio, rating, rmvpe

    f0, confidence = rmvpe.pitch(audio.load(path), device)
    return along.contour(rating.Track(f0, confidence, None, rmvpe.HOP_SECONDS))


def listenable(path: Path) -> bytes:
    """A take as an mp3, which every browser plays (an Apple Lossless one, only Safari)."""
    import tempfile

    from zong import audio

    if path.suffix.lower() == ".mp3":
        return path.read_bytes()
    with tempfile.TemporaryDirectory() as folder:
        audio.save_mp3(audio.load(path, rate=44_100), 44_100, Path(folder) / "take.mp3")
        return (Path(folder) / "take.mp3").read_bytes()


@dataclass
class Replay:
    """A take over its song's melody, as the page shows it."""

    title: str
    take: str  # which take it is, as the page says it
    sung: list[float | None]  # the take's pitch every CONTOUR_HOP (sung())
    contour: list[float | None]  # the melody as the take goes, its notes and its lines (laid())
    notes: list[list[float]] | None
    lines: list[dict]
    key: int  # how many semitones above the original's the take's instrument plays (under it if negative)
    apart: int  # how many semitones above where the instrument plays it the melody is drawn: where the voice sings it
    lean: float  # how far from the melody as drawn the voice sits all through, in semitones (under it if negative)
    audio: bytes  # the take, as an mp3

    def shown(self) -> dict:
        """What the page draws."""
        return {"title": self.title, "take": self.take, "lines": self.lines, "notes": self.notes,
                "lean": round(self.lean, 2), "sits": abs(self.lean) >= SITS, "contour": {"hop": CONTOUR_HOP, "pitch": self.contour},
                "sung": {"hop": CONTOUR_HOP, "pitch": self.sung}}


def of(title: str, label: str, path: Path, take, original, contour: list[float | None],
       notes: list[list[float]] | None, lines: list[dict], device: str | None = None) -> Replay:
    """A take (the recording at `path`, and what was kept of it: a melody.Melody, or None) over its song's
    original: its melody.Melody, its singer's pitch all through (`contour`), and the tab's notes and the lines
    shown when singing along to it (along.Song's). `device`: see sung()."""
    mine = sung(path, device)
    followed = zong_core.follow(
        packed(mine), take and take.heard(), packed(contour), original.heard(),
        None if notes is None else [zong_core.Note(start=start, end=end, pitch=pitch) for start, end, pitch in notes], sung_lines(lines))
    return Replay(title, label, mine, unpacked(followed.contour),
                  None if followed.notes is None else [[note.start, note.end, round(note.pitch, 2)] for note in followed.notes],
                  shown(followed.lines), followed.key, followed.apart, followed.lean, listenable(path))


class Session:
    """Replaying takes from `zong serve`'s page: the songs and takes it can pick (`songs()`: [{"title", "takes":
    [when each was recorded, oldest first]}…]), and one of them laid along its melody (`prepare(title, number)`,
    which raises ValueError for a take that isn't there) when the page asks for it. One at a time; the latest few
    are kept, as the page asks for what to draw, then for the take itself, and may come back to it: until `version(title,
    number)` changes, as numbers do once a take is deleted."""

    KEPT = 3

    def __init__(self, songs: Callable[[], list[dict]], prepare: Callable[[str, int], Replay],
                 version: Callable[[str, int], object] = lambda title, number: None):
        self.songs, self._prepare, self._version = songs, prepare, version
        self._ready: dict[tuple[str, int, object], Replay] = {}
        self._lock = threading.Lock()

    def take(self, title: str, number: int) -> Replay:
        with self._lock:
            asked = title, number, self._version(title, number)
            if asked not in self._ready:
                self._ready[asked] = self._prepare(title, number)
                for oldest in list(self._ready)[:-self.KEPT]:
                    del self._ready[oldest]
            return self._ready[asked]


class Server(ThreadingHTTPServer):
    """The page that replays one take, on this Mac only: http://127.0.0.1:<its port>/. It answers what
    `zong serve` does of a take to replay (phone.Server), for this one, whatever is asked for."""

    daemon_threads = True

    def __init__(self, replay: Replay, port: int = 0):
        super().__init__(("127.0.0.1", port), _Handler)
        self.replay = replay

    def server_bind(self) -> None:  # not HTTPServer's, which looks this Mac's name up (socket.getfqdn): slow, unneeded
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = str(self.server_address[0]), self.server_address[1]

    def handle_error(self, request, client_address) -> None:
        pass  # a page closed while it was being answered


class _Handler(BaseHTTPRequestHandler):
    server: Server
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args) -> None:
        pass

    def _reply(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        # Only for this page by its address: a site whose name was made to lead here isn't answered.
        port, path = self.server.server_port, urlsplit(self.path).path
        if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return self._reply(404, "text/plain", b"Not found")
        if path == "/":
            return self._reply(200, "text/html; charset=utf-8", page('data-only="replay"'))
        if path == "/replay/take":
            return self._reply(200, "application/json", json.dumps(self.server.replay.shown()).encode())
        if path == "/replay/audio":
            return self._reply(200, "audio/mpeg", self.server.replay.audio)
        self._reply(404, "text/plain", b"Not found")
