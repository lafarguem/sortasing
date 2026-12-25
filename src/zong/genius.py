"""Recognizing a song you haven't recorded before by searching Genius for its lyrics, and reading a song's lyrics
as Genius writes them (lyrics()), to show while singing along (along.py).

Genius's API finds songs but doesn't give their lyrics: those are read from the song's page on genius.com.
"""

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, replace

from zong import zong_core

API = "https://api.genius.com/search"
SONGS = "https://api.genius.com/songs"
PAGE = "https://genius.com/songs"  # /<id> leads to the song's page

_ORIGINAL = ("cover_of", "live_version_of")  # how Genius links a song's page to the song it's another version of


class GeniusError(Exception):
    pass


class InvalidToken(GeniusError):
    pass


@dataclass
class Candidate:
    title: str
    artist: str
    genius_id: int
    sure: bool = False  # it came first for at least two searches, and more often than any other song


def search(query: str, token: str) -> list[dict]:
    """Songs Genius returns for a query, best match first."""
    body = _get(f"{API}?{urllib.parse.urlencode({'q': query})}", token)
    return [hit["result"] for hit in body["hits"] if hit["type"] == "song"]


def song(genius_id: int, token: str) -> dict:
    """A song's page on Genius, with how it's linked to other songs (the one it's a cover of, say)."""
    return _get(f"{SONGS}/{genius_id}", token)["song"]


def _get(url: str, token: str) -> dict:
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "User-Agent": "zong"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)["response"]
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise InvalidToken("Genius rejected the access token; run `zong init` to change it") from None
        raise GeniusError(f"Genius search failed (HTTP {e.code})") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise GeniusError(f"Couldn't reach Genius ({getattr(e, 'reason', e)})") from None


def lyrics(genius_id: int) -> tuple[str, list[str]]:
    """A song's page on genius.com and its lyrics, line by line, without the headings ("[Chorus]"). Raises
    GeniusError if the page can't be got; the lines are empty if it has no lyrics (an instrumental, or a page
    written another way)."""
    request = urllib.request.Request(f"{PAGE}/{int(genius_id)}", headers={"User-Agent": "zong"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            url, html = response.url, response.read(8 << 20).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise GeniusError(f"Genius didn't give the lyrics (HTTP {e.code})") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise GeniusError(f"Couldn't reach Genius ({getattr(e, 'reason', e)})") from None
    return url, zong_core.lyrics_in(html)


def snippets(lines: list[str]) -> list[str]:
    """Distinct chunks of 6-10 words, spread across the take, to search for: 5 at most."""
    return zong_core.searches(lines)


def identify(lines: list[str], token: str) -> list[Candidate]:
    """The likeliest song the transcribed lines are from, by its original artist (see original()): none if Genius finds
    nothing. Covers of a song share its title, so they count together; translations and playlists don't (core/src/genius.rs)."""
    found = [[zong_core.Hit(title=result["title"], artist=result["primary_artist"]["name"], id=result["id"])
              for result in search(query, token)] for query in snippets(lines)]
    if (guess := zong_core.guess(found)) is None:
        return []
    candidate = Candidate(guess.title, guess.artist, guess.id, guess.sure)
    try:
        return [original(candidate, token)]
    except GeniusError:
        return [candidate]  # it's still the song you sang, if maybe as someone's cover of it


def original(candidate: Candidate, token: str) -> Candidate:
    """The song `candidate` is a cover or a live version of, when Genius links it to one. Only one of the same
    title, though: a cover in another language is sung to other words, so to Zong it's a song of its own."""
    for link in song(candidate.genius_id, token).get("song_relationships") or []:
        if link.get("relationship_type") in _ORIGINAL and len(originals := link.get("songs") or []) == 1:
            if zong_core.same_title(originals[0]["title"], candidate.title):
                return replace(candidate, artist=originals[0]["primary_artist"]["name"].strip(),
                               genius_id=originals[0]["id"])
    return candidate


def is_confident(candidates: list[Candidate]) -> bool:
    return bool(candidates) and candidates[0].sure
