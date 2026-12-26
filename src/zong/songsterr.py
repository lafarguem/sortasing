"""A song's tab from Songsterr, to sing along to its notes (tab.py), without saving a Guitar Pro file first.

Songsterr turns away pages and API calls that don't come from a browser (a "Quick check"), so a bookmark does the
asking: clicked on the song's tab on songsterr.com, it reads where Songsterr keeps that tab (the song, its revision
and tracks, which the page embeds) and opens Zong's page on this Mac with it, in a small window. While `zong original <song>
--songsterr` waits, that page is served here (Waiting), and hands it on: each track is then downloaded from
Songsterr's CDN, which serves anyone, and read (tracks()). The page `zong` opened follows it (/status): reading,
then found, when it closes itself, or why the tab doesn't fit.

- A track is a list of bars, each with its beats: how long (a fraction of a whole note, dots and tuplets counted in),
  and the notes, as a string and a fret on the track's tuning (string 0 the highest).
- Bars are laid out by the track with the most: time signatures, repeats (`repeatStart`, and `repeat`, the times the
  section is played, on its last bar), alternate endings (the times through it's played on), and tempo changes.
- Drum tracks aren't downloaded: they have no melody.
- A voice's track has the words sung on it (`newLyrics`): a text, its syllables set apart by spaces and hyphens
  ("bo-ring a-way"), from the bar it starts at (`offset`, counted from 1). It doesn't say which note each is sung
  on: they go one a note, in order, rests and notes tied to the one before passed over. On a tab
  of 299 such notes, the text had 298 syllables; on another, 166 for 137 notes: more of its last line written
  than is sung, which falls off the end. Only the first text is read (others would be other verses, on a repeat).
- Songsterr's API answers anyone where a song's tab is kept (/api/meta/<song>), and which songs match a search
  (/api/songs): `zong original --songsterr` asks it (find(), fetch()), and falls back on the bookmark if it
  doesn't answer, as its pages don't to anything but a browser.

As in songsterr-downloader (github.com/Metaphysics0/songsterr-downloader, MIT), whose bookmarklet this one follows.
"""

import gzip
import json
import re
import socketserver
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, urlencode, urlsplit

from zong import zong_core
from zong.tab import TabError

PORT = 8766  # the bookmark opens the page there, so it can't change
CDNS = ("https://dqsljvtekg760.cloudfront.net", "https://d3d3l6a6rcgkaf.cloudfront.net")
API = "https://www.songsterr.com/api"


def song(sent, song_id: int | None = None) -> zong_core.SongsterrSong:
    """Where Songsterr keeps a tab: what the bookmark sent, checked, as anything can open the page with anything; or, with
    its `song_id`, what the API answered. Raises TabError."""
    try:
        return zong_core.songsterr_song(json.dumps(sent), song_id)
    except zong_core.Unusable as e:  # pyright: ignore[reportGeneralTypeIssues] (generated)
        raise TabError(str(e)) from None


def _ask(path: str, timeout: float = 15):
    """What Songsterr's API answers. Raises TabError."""
    request = urllib.request.Request(f"{API}/{path}", headers={"User-Agent": "zong", "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(8 << 20)
            if response.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
        return json.loads(body)
    except urllib.error.HTTPError as e:
        raise TabError(f"Songsterr didn't answer (HTTP {e.code})") from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise TabError(f"Songsterr couldn't be reached ({getattr(e, 'reason', e)})") from None


def find(title: str, artist: str | None = None, limit: int = 3) -> list[int]:
    """The songs Songsterr has tabs of under this very title, as it ranks them, this artist's first: the song
    itself, and other tabs of it (as written for another instrument, say, which have no voice). Raises TabError."""
    hits = _ask(f"songs?{urlencode({'pattern': f'{artist} {title}' if artist else title, 'size': 20})}")
    return zong_core.songsterr_found(json.dumps(hits), title, artist)[:limit]


def fetch(song_id: int) -> zong_core.SongsterrSong:
    """Where Songsterr keeps a song's tab, as the bookmark would send it. Raises TabError."""
    return song(_ask(f"meta/{int(song_id)}"), song_id)


def song_id(url: str) -> int | None:
    """The song a tab's page on songsterr.com is of (as Song.url), or "songsterr:<song>" (see originals.lay_songsterr())."""
    found = re.search(r"^(?:https://www\.songsterr\.com/.*-s|songsterr:)(\d+)$", url)
    return int(found.group(1)) if found else None


def download(tab: zong_core.SongsterrSong, timeout: float = 15) -> list[tuple[zong_core.SongsterrTrack, dict]]:
    """The tab's tracks (but its drums), each as Songsterr writes it. Raises TabError if none could be got."""
    wanted = sorted((t for t in tab.tracks if not t.drums), key=lambda t: t.part)
    if not wanted:
        raise TabError("it has only drums")

    def get(track: zong_core.SongsterrTrack) -> dict | str:
        """The track, or why it couldn't be got."""
        why = ""
        for cdn in CDNS:
            request = urllib.request.Request(f"{cdn}/{tab.id}/{tab.revision}/{tab.image}/{track.part}.json",
                                             headers={"User-Agent": "zong", "Accept-Encoding": "gzip"})
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    body = response.read(64 << 20)
                    if response.headers.get("Content-Encoding") == "gzip":
                        body = gzip.decompress(body)
                    got = json.loads(body)
                return got if isinstance(got, dict) else "it isn't a track"
            except urllib.error.HTTPError as e:
                why = f"HTTP {e.code}"
                if e.code not in (403, 404):  # another of the CDNs may have it, else it's not worth asking
                    break
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
                return str(getattr(e, "reason", e))
        return why

    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(get, wanted))
    found = [(track, payload) for track, payload in zip(wanted, got) if isinstance(payload, dict)]
    if not found:
        raise TabError(f"its tracks couldn't be downloaded from Songsterr ({got[0]})")
    return found


def tracks(found: list[tuple[zong_core.SongsterrTrack, dict]]) -> list[zong_core.Track]:
    """What was downloaded, read (core/src/tab/songsterr.rs). Raises TabError."""
    try:
        return zong_core.songsterr_tracks([track for track, _ in found], [json.dumps(written) for _, written in found])
    except zong_core.Unusable as e:  # pyright: ignore[reportGeneralTypeIssues] (generated)
        raise TabError(str(e)) from None


def search(query: str) -> str:
    """Songsterr's page of the tabs it has for this."""
    return f"https://www.songsterr.com/?pattern={quote(query)}"


def bookmarklet(port: int = PORT) -> str:
    """The bookmark, clicked on a song's tab on songsterr.com: it opens a small window of Zong's page with where
    the tab is, which hands it on, and closes once the tab is found (a window a script opened may close itself)."""
    script = """(function () {
  var page = 'http://127.0.0.1:PORT/';
  var popup = null;
  function fail(why) { if (popup) popup.close(); alert('Zong: ' + why); }
  var ids = location.pathname.match(/-s(\\d+)/g);
  if (!/(^|\\.)songsterr\\.com$/.test(location.hostname) || !ids) {
    return fail('open a song\\u2019s tab on songsterr.com, then click this bookmark.');
  }
  var id = Number(ids[ids.length - 1].slice(2));
  /* Opened now, on the click: a window opened later, once the page is read again, would be blocked. */
  popup = window.open('', 'zong', 'popup,width=480,height=260');
  function read(doc) {
    try {
      var current = JSON.parse(doc.getElementById('state').textContent).meta.current;
      return current && current.songId === id ? current : null;
    } catch (e) { return null; }
  }
  function send(c) {
    var tab = JSON.stringify({songId: c.songId, revisionId: c.revisionId, image: c.image, title: c.title,
      artist: c.artist, url: location.origin + location.pathname,
      tracks: (c.tracks || []).map(function (t) {
        return {partId: t.partId, instrumentId: t.instrumentId, name: t.title || t.name, tuning: t.tuning,
                isDrums: t.isDrums};
      })});
    var to = page + '#' + encodeURIComponent(tab);
    if (popup) popup.location.href = to; else location.href = to;
  }
  var current = read(document);
  if (current) return send(current);
  /* Songsterr changes song without reloading: the page then describes the first one. */
  var again = function () { fail('couldn\\u2019t read this tab: reload the page, and click again.'); };
  fetch(location.href, {credentials: 'include'}).then(function (r) { return r.text(); }).then(function (html) {
    var fresh = read(new DOMParser().parseFromString(html, 'text/html'));
    fresh ? send(fresh) : again();
  }).catch(again);
})();""".replace("PORT", str(port))
    return "javascript:" + quote(re.sub(r"\s*\n\s*", " ", script), safe="")


_PAGE = """<!doctype html>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Zong: a tab from Songsterr</title>
<style>
:root { color-scheme: light dark; --fg: #1d1d1f; --mut: #6e6e73; --bg: #fafafa; --card: #fff; --bd: #ddd;
        --acc: #2456c7; --ok: #0a7a2f; --bad: #b3261e; }
@media (prefers-color-scheme: dark) { :root { --fg: #e8e8ea; --mut: #9a9aa0; --bg: #141416; --card: #1e1e22;
        --bd: #33333a; --acc: #7ea2ff; --ok: #5fd27f; --bad: #ff7a70; } }
body { margin: 0; background: var(--bg); color: var(--fg); font: 16px/1.5 system-ui, -apple-system, sans-serif; }
main { max-width: 40rem; margin: 0 auto; padding: 2rem 1rem; }
h1 { font-size: 1.4rem; margin: 0 0 1rem; }
ol { padding-left: 1.3rem; } li { margin: .6rem 0; } a { color: var(--acc); }
.bookmark { display: inline-block; padding: .3rem .8rem; border: 1px solid var(--bd); border-radius: 999px;
            background: var(--card); color: var(--fg); text-decoration: none; font-weight: 600; cursor: grab; }
#status { margin-top: 1.5rem; padding: 1rem; border: 1px solid var(--bd); border-radius: .6rem;
          background: var(--card); }
#status.ok { border-color: var(--ok); } #status.bad { border-color: var(--bad); }
.ok { color: var(--ok); } .bad { color: var(--bad); } .mut { color: var(--mut); font-size: .9rem; }
textarea { width: 100%; box-sizing: border-box; font: 12px ui-monospace, Menlo, monospace; }
body.sending h1, body.sending ol { display: none; }
body.sending main { padding-top: 1rem; } body.sending #status { margin-top: 0; }
</style>
<main>
<h1>A tab of “{song}” from Songsterr</h1>
<ol>
<li>The first time: drag this to your bookmarks bar ({bar}):
  <a class="bookmark" href="{bookmarklet}">To Zong</a>
  <details class="mut"><summary>Or add it by hand</summary>
  Make a bookmark of any page, then edit it: name it <b>To Zong</b>, and paste this as its address.
  <textarea rows="4" readonly onclick="this.select()">{bookmarklet}</textarea></details></li>
<li>Open the song’s tab on Songsterr: <a href="{search}" target="_blank" rel="noopener">find “{query}”</a>.
  One with the singer’s track (often named after them, or “Vocals”).</li>
<li>Click the <b>To Zong</b> bookmark there.</li>
</ol>
<div id="status"></div>
</main>
<script>
var box = document.getElementById('status');
function say(text, kind, note) {
  box.className = kind || '';
  box.textContent = text;
  if (note) {
    var small = document.createElement('div');
    small.className = 'mut';
    small.textContent = note;
    box.appendChild(small);
  }
}
var GONE = 'Zong isn’t waiting for a tab anymore: {again}.';

/* Opened by the bookmark, with the tab after the #: hand it on, then close once it's found. */
function send() {
  var sent = location.hash.slice(1);
  if (!sent) return false;
  document.body.className = 'sending';
  history.replaceState(null, '', location.pathname);
  var tab;
  try { tab = JSON.parse(decodeURIComponent(sent)); } catch (e) { say('That isn’t a tab.', 'bad'); return true; }
  say('Reading “' + (tab.title || 'the tab') + '”…');
  fetch('/tab', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(tab)})
    .then(function (r) { return r.json(); })
    .then(function (answer) {
      say(answer.message, answer.ok ? 'ok' : 'bad', answer.ok ? '' : 'Click the bookmark on another tab of it.');
      if (answer.ok) setTimeout(function () { window.close(); }, 1500);
    })
    .catch(function () { say(GONE, 'bad'); });
  return true;
}

/* Opened by zong: follow what becomes of the tabs the bookmark sends, and close once one is found. */
function follow() {
  say('Waiting for the tab…', '', 'Zong stops waiting when you {stop}.');
  var shown = '';
  function check() {
    fetch('/status').then(function (r) { return r.json(); }).then(function (now) {
      if (now.message !== shown) {
        shown = now.message;
        if (now.state === 'reading') say(now.message);
        else if (now.state === 'failed') say(now.message, 'bad', 'Still waiting: click the bookmark on another tab of it.');
        else if (now.state === 'done') say(now.message, 'ok', 'This page closes itself.');
      }
      if (now.state !== 'done') return setTimeout(check, 500);
      setTimeout(function () {
        window.close();
        say(now.message, 'ok', 'You can close this page.');  // when the browser doesn't let it close
      }, 2500);
    }).catch(function () { say(GONE, 'bad'); });
  }
  check();
}

window.addEventListener('hashchange', send);  // the bookmark's window, sent another tab
if (!send()) follow();
</script>
"""


def page(song_name: str, query: str, port: int = PORT, stop: str = "press Ctrl+C in the terminal",
         again: str = "run zong original <song> --songsterr again") -> str:
    """`stop` and `again`: what you do to have it stop waiting for a tab, and wait again."""
    return (_PAGE.replace("{stop}", stop).replace("{again}", again).replace("{song}", escape(song_name)).replace("{query}", escape(query))
            .replace("{search}", escape(search(query))).replace("{bookmarklet}", escape(bookmarklet(port)))
            .replace("{bar}", "⌘⇧B shows it"))


class Waiting(ThreadingHTTPServer):
    """Zong's page while it waits for a tab: what the bookmark sends goes to `received(sent)`, which answers
    (whether it was laid over the recording, what to say); once one is, it stops, when the page that follows it
    has been told (or after LINGER seconds, if none is open)."""

    daemon_threads = True
    LINGER = 3.0
    see = " (see the terminal)"  # where to follow what it does

    def __init__(self, port: int, shown: str, received: Callable[[object], tuple[bool, str]]):
        super().__init__(("127.0.0.1", port), _Handler)
        self.shown, self.received, self.done = shown, received, False
        self.state = {"state": "waiting", "message": ""}  # what /status says: "reading", "failed" or "done" next
        self._one = threading.Lock()  # a tab at a time
        self._told = threading.Event()

    def server_bind(self) -> None:  # not HTTPServer's, which looks this Mac's name up (socket.getfqdn): slow, unneeded
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = str(self.server_address[0]), self.server_address[1]

    def handle_error(self, request, client_address) -> None:
        pass

    def receive(self, sent) -> tuple[bool, str]:
        with self._one:
            if self.done:
                return True, self.state["message"]
            title = sent.get("title") if isinstance(sent, dict) and isinstance(sent.get("title"), str) else ""
            self.state = {"state": "reading", "message": f"Reading “{title[:300] or 'the tab'}”…{self.see}"}
            ok, message = self.received(sent)
            self.state = {"state": "done" if ok else "failed", "message": message}
            if ok:
                self.done = True
                threading.Thread(target=self._stop, daemon=True).start()
            return ok, message

    def status(self) -> dict:
        state = dict(self.state)
        if state["state"] == "done":
            self._told.set()
        return state

    def _stop(self) -> None:
        self._told.wait(self.LINGER)
        self.shutdown()


class _Handler(BaseHTTPRequestHandler):
    server: Waiting

    def log_message(self, format, *args) -> None:
        pass

    def _reply(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _local(self) -> bool:
        """Whether the request is for this page by its address (a site whose name was made to lead here isn't)."""
        return self.headers.get("Host") in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}")

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if not self._local() or path not in ("/", "/status"):
            return self._reply(404, "text/plain", b"Not found")
        if path == "/status":
            return self._reply(200, "application/json", json.dumps(self.server.status()).encode())
        self._reply(200, "text/html; charset=utf-8", self.server.shown.encode())

    def do_POST(self) -> None:
        # Another site's page can't send JSON here: that needs a permission this page never gives.
        if not self._local() or self.path != "/tab" or self.headers.get_content_type() != "application/json":
            return self._reply(404, "text/plain", b"Not found")
        try:
            length = int(self.headers.get("Content-Length") or 0)
            sent = json.loads(self.rfile.read(length)) if 0 < length <= 1 << 20 else None
        except ValueError:
            sent = None
        ok, message = self.server.receive(sent)
        self._reply(200, "application/json", json.dumps({"ok": ok, "message": message}).encode())
