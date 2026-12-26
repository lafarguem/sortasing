import socket
import threading

import pytest

from zong import genius, zong_core


def hit(title, artist, id):
    return {"title": title, "primary_artist": {"name": artist}, "id": id}


def fake_search(results_by_query):
    return lambda query, token: results_by_query.get(query, [])


def test_snippets_are_distinct_6_to_10_word_chunks():
    lines = ["one two three four five six seven", "One two three, four five six seven!", "short line",
             "a b c d e f g h i j k l"]
    # Repeats (a chorus) are searched once; short lines join the next; leftovers under 6 words are dropped.
    assert genius.snippets(lines) == ["one two three four five six seven", "short line a b c d e f g h"]


def test_snippets_are_spread_across_the_take():
    lines = [f"line {i} has quite a few words in it" for i in range(20)]
    picked = genius.snippets(lines)
    assert picked[0] == lines[0] and picked[-1] == lines[-1] and len(picked) == 5


def test_covers_vote_together_and_translations_are_ignored(monkeypatch):
    lines = [f"lyric line number {i} of the song" for i in range(3)]
    monkeypatch.setattr(genius, "search", fake_search({
        lines[0]: [hit("Harbor Lights", "Genius English Translations", 9), hit("Harbor Lights", "The Originals", 1)],
        lines[1]: [hit("Harbor Lights (Acoustic)", "Some Cover Band", 2), hit("Other Song", "X", 3)],
        lines[2]: [hit("Other Song", "X", 3), hit("Harbor Lights", "The Originals", 1)],
    }))
    ranked = genius.identify(lines, "token")
    assert (ranked[0].title, ranked[0].artist) == ("Harbor Lights", "The Originals")
    assert genius.is_confident(ranked)


@pytest.mark.parametrize("firsts, confident", [((2, 1), True), ((1, 0), False), ((2, 2), False), ((3,), True)])
def test_confidence_needs_two_clear_first_places(monkeypatch, firsts, confident):
    lines = [f"lyric line number {i} of the song" for i in range(5)]
    first = [hit(f"Song {n}", "Someone", n) for n, count in enumerate(firsts) for _ in range(count)]
    monkeypatch.setattr(genius, "search", fake_search({line: [song] for line, song in zip(lines, first)}))
    assert genius.is_confident(genius.identify(lines, "token")) is confident


def linked(kind, *songs):
    """A song's page on Genius, linked to `songs` as `kind` (its "cover_of"…)."""
    return {"song_relationships": [{"relationship_type": kind, "songs": list(songs)}]}


def found_first(monkeypatch, version):
    """Two lines of Harbor Lights, for which Genius finds `version` of it first and the original second."""
    lines = [f"lyric line number {i} of the song" for i in range(2)]
    monkeypatch.setattr(genius, "search", fake_search({
        line: [version, hit("Harbor Lights", "The Originals", 1)] for line in lines}))
    return lines


@pytest.mark.parametrize("version, kind", [(hit("Harbor Lights", "Some Cover Singer", 2), "cover_of"),
                                           (hit("Harbor Lights (Live in Lisbon)", "The Originals", 2), "live_version_of")])
def test_a_cover_or_live_version_found_first_is_taken_back_to_its_original(monkeypatch, genius_pages, version, kind):
    genius_pages[2] = linked(kind, hit("Harbor Lights", "The Originals", 1))
    looked_up = []
    monkeypatch.setattr(genius, "song", lambda genius_id, token: looked_up.append(genius_id) or genius_pages[genius_id])

    ranked = genius.identify(found_first(monkeypatch, version), "token")

    assert (ranked[0].title, ranked[0].artist, ranked[0].genius_id) == ("Harbor Lights", "The Originals", 1)
    assert genius.is_confident(ranked)
    assert looked_up == [2]  # only the song it's likely to be


@pytest.mark.parametrize("page", [
    linked("cover_of", hit("Luces del Puerto", "Los Originales", 1)),  # a translation: sung to other words
    linked("cover_of", hit("Harbor Lights", "The Originals", 1), hit("Winter Town", "The Snowmen", 4)),  # a medley
    linked("samples", hit("Harbor Lights", "The Originals", 1)),
    {},  # not linked to any song
])
def test_otherwise_the_song_found_first_stays(monkeypatch, genius_pages, page):
    genius_pages[2] = page
    ranked = genius.identify(found_first(monkeypatch, hit("Harbor Lights", "Some Cover Singer", 2)), "token")
    assert (ranked[0].title, ranked[0].artist, ranked[0].genius_id) == ("Harbor Lights", "Some Cover Singer", 2)


def test_the_song_found_first_stays_if_genius_cant_say_what_its_a_cover_of(monkeypatch):
    def unreachable(genius_id, token):
        raise genius.GeniusError("Couldn't reach Genius (timed out)")

    monkeypatch.setattr(genius, "song", unreachable)
    ranked = genius.identify(found_first(monkeypatch, hit("Harbor Lights", "Some Cover Singer", 2)), "token")
    assert (ranked[0].artist, ranked[0].genius_id) == ("Some Cover Singer", 2)


PAGE = """<html><body><div id="lyrics-root">
<div data-lyrics-container="true" class="a"><div data-exclude-from-selection="true"><button>12 Contributors</button>
<h2>Harbor Lights Lyrics</h2><p>A song about a harbor.<br>Read more</p></div>[Verse 1]<br/>
<a href="/1/note"><span>The harbor lights are low<br>And I&#x27;m</span></a> going <i>home</i><br><br>[Chorus: Bea &amp; Al]<br>
Oh, the tide (The tide)</div>
<div data-exclude-from-selection="true"><div id="ad"><img src="x.png">You might also like</div></div>
<div data-lyrics-container="true" class="a">Carry me\u200b<br>[Outro]</div>
</div><footer>About Genius<br>Sign up</footer></body></html>"""


def test_a_songs_lyrics_are_read_from_its_page_without_its_headings():
    assert zong_core.lyrics_in(PAGE) == ["The harbor lights are low", "And I'm going home", "Oh, the tide (The tide)",
                                      "Carry me"]
    assert zong_core.lyrics_in("<html><body><p>Lyrics for this song have yet to be released.</p></body></html>") == []


@pytest.mark.parametrize("answer", [b"", b"HTTP/1.1 200 OK\r\nContent-Length: 90\r\n\r\n{", b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\n<html>"])
def test_an_answer_cut_off_is_a_genius_error(monkeypatch, answer):
    with socket.create_server(("127.0.0.1", 0)) as listening:
        def reply():
            connection, _ = listening.accept()
            with connection:
                connection.recv(4096)
                connection.sendall(answer)

        threading.Thread(target=reply, daemon=True).start()
        monkeypatch.setattr(genius, "API", f"http://127.0.0.1:{listening.getsockname()[1]}/search")
        with pytest.raises(genius.GeniusError):
            genius.search("la la la", "token")
