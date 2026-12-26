"""A song's original: the recording its takes are rated against, with its lyrics and its tab, and what they're for,
singing along to it (along.py) and replaying a take over it (replay.py)."""

import re
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from zong import audio, feedback, genius, library as lib, melody, models, rating, zong_core
from zong.library import Library, Take
from zong.listener import Listener

if TYPE_CHECKING:
    from zong import along, isolate, replay

MIN_WORDS = zong_core.limits().fewest_words  # heard in an original, or there's no melody to follow
TRACK_HINT = ": --track picks a track by its name instead"  # in what keep_tab() says, for the terminal


class TooFewWords(Exception):
    """There isn't enough singing in a recording to follow its melody."""

    def __init__(self, words: int):
        super().__init__(f"only {words} words heard")
        self.words = words


# The recording

def follow(recording: Path, language: str | None, listener: Listener) -> tuple[melody.Melody, list, "isolate.Stems"]:
    """An original's melody (see melody.extract()), its singer's pitch all through (along.contour()) and
    its stems, all timed alike. Raises audio.AudioError, or TooFewWords."""
    from zong import along, isolate, transcribe
    from zong.hearing import Hearing

    with listener.step("Listening to the recording…"):
        samples = audio.load(recording)
        start, end = audio.playing_bounds(samples)
    if end <= start:
        start, end = 0.0, len(samples) / audio.SAMPLE_RATE
    with models.using:
        hearing = Hearing(end - start, listener.progress)
        with listener.step("Separating the voice from the instruments…"):
            hearing.open()
            with hearing.step(hearing.separating) as part:
                stems = isolate.separate(recording, start, end - start, part)
        with listener.step("Transcribing the lyrics…"), hearing.step(hearing.hearing) as part:
            lines = transcribe.transcribe(stems.vocals_16k(), language, part)
        with listener.step("Following the melody…"), hearing.step(hearing.measuring):
            track = rating.pitch_track(stems)
            sung = melody.extract(stems, lines, track)
    if len(sung.words) < MIN_WORDS:
        raise TooFewWords(len(sung.words))
    return sung, along.contour(track), stems


def keep(songs: Library, song: str, sung, contour, stems, source: str, shown: str, title: str | None,
         genius_token: str | None, listener: Listener) -> None:
    """Keeps a recording followed (follow()) as the song's original, and gets its lyrics from Genius."""
    with listener.step("Saving the recording to sing along to…"):
        songs.set_original(song, sung, source, title, contour, stems)
    listener.original_kept(song, shown, len(sung.lines),
                           sum(t.melody is None for t in songs.takes_of(song, melody=True)))
    write_lyrics(songs, song, genius_token, listener)


# Its lyrics

def write_lyrics(songs: Library, song: str, token: str | None, listener: Listener) -> None:
    """Gets the song's lyrics from Genius, to show while singing along instead of the words heard in its
    original, and times them in it (along.written()). Only for a song Genius recognized a take of."""
    original, genius_id = songs.original(song), songs.genius_id(song)
    if genius_id is None or original is None or original.melody is None:
        return
    try:
        if token:  # a take may have been recognized as someone's cover of it, written their way
            genius_id = genius.original(genius.Candidate(song, "", genius_id), token).genius_id
        with listener.step(f"Getting the lyrics of “{song}” from Genius…"):
            url, text = genius.lyrics(genius_id)
    except genius.GeniusError as e:
        listener.lyrics_failed(song, str(e))
        return
    lines = time_lyrics(songs, song, {"from": url, "text": text})
    listener.lyrics_timed(song, len(lines), bool(text))


def time_lyrics(songs: Library, song: str, lyrics: dict | None = None) -> list[dict]:
    """Times the song's written lyrics (`lyrics`, just fetched, or else those kept) in its original, by
    the words heard in it and those its tab writes under its notes, and keeps them. To do again when its tab
    changes. The lines timed: none if there are no lyrics, or they aren't what's sung."""
    from zong import along

    original = songs.original(song)
    lyrics = lyrics or original.lyrics
    if not lyrics or "text" not in lyrics:
        return []
    lines = along.written(lyrics["text"], original.melody, (original.tab or {}).get("words")) or []
    songs.set_lyrics(song, {"from": lyrics["from"], "text": lyrics["text"], "lines": lines})
    return lines


def lines_shown(original: lib.Original) -> list[dict]:
    """An original's lines, timed in its recording, as shown when singing along: its lyrics as written; else the
    words its tab writes under its notes; else the words heard."""
    from zong import along

    return ((original.lyrics or {}).get("lines") or along.from_tab((original.tab or {}).get("words") or [])
            or along.lines(original.melody))


# Its tab

def not_the_melody(tab: str, song: str, track: str | None = None) -> str:
    if track:
        return (f"No track of {tab} named “{track}” matches the melody of “{song}”.")
    return (f"No track of {tab} matches the melody of “{song}”. Check that it's a tab of this song, with "
            "its melody.")


def keep_tab(songs: Library, song: str, placed, source: str, shown: str, name: str | None = None) -> str:
    """Keeps a tab laid over the song's recording (tab.Placed), from `source` (a file, a link), with the `name` it has
    there: what to say."""
    from zong.tab import LAID

    words = [[word.text, word.start, word.end, [[part.text, part.start] for part in word.syllables]] for word in placed.words or []]
    songs.set_tab(song, {"file": source, "name": name, "track": placed.track, "notes": [[n.start, n.end, n.pitch] for n in placed.notes],
                         "share": round(placed.share, 3), "key": placed.key, "tracks": placed.tracks, "words": words, "laid": LAID})
    time_lyrics(songs, song)  # by the words under the tab's notes, if it writes them
    key = "" if not placed.key else (f", written {abs(placed.key)} semitone{'' if abs(placed.key) == 1 else 's'} "
                                     f"{'under' if placed.key > 0 else 'over'} the recording (a capo?)")
    close = "" if not placed.close else (f" “{placed.close}” is nearly as close{TRACK_HINT}.")
    return (f"Singing along to “{song}” now follows “{placed.track}” in "
            f"{shown}{key}.{close}")


def tab_name(song: str, tab: dict) -> str:
    """What a song's tab is called: the file's name, or the song's on Songsterr (read in its link, if it was kept
    before its name was)."""
    from zong import songsterr

    if songsterr.song_id(tab["file"]) is None:
        return Path(tab["file"]).name
    name = tab.get("name")
    if not name and (slug := re.search(r"/([^/]+)-tab-s\d+$", tab["file"])):
        ends = "-" + re.sub(r"[^a-z0-9]+", "-", song.casefold().replace("'", "").replace("’", "")).strip("-")
        by = slug[1].removesuffix(ends)
        words = by.replace("-", " ").title()
        name = f"{song} by {words}" if by != slug[1] else words
    return f"{name}, on Songsterr" if name else "Songsterr"


def lay_songsterr(songs: Library, song: str, tab: "zong_core.SongsterrSong", contour: list, track: str | None,
                  listener: Listener) -> tuple[str | None, str]:
    """Downloads a tab from Songsterr and lays it over the song's recording: what to say if it was kept (else
    None), and why not. Raises tab.TabError."""
    from zong import songsterr, tab as tabs

    shown = f"Songsterr's tab of “{tab.title}”" + (f" by {tab.artist}" if tab.artist else "")
    listener.tab_found(shown)
    with listener.step("Downloading its tracks from Songsterr…"):
        found = songsterr.download(tab)
    with listener.step("Finding the melody in the tab…"):
        placed = tabs.place(songsterr.tracks(found), contour, track)
    if placed is None:
        return None, not_the_melody(shown, song, track)
    name = f"{tab.title} by {tab.artist}" if tab.artist else tab.title
    return keep_tab(songs, song, placed, tab.url or f"songsterr:{tab.id}", shown, name), ""


def find_on_songsterr(songs: Library, song: str, contour: list, track: str | None,
                      listener: Listener) -> tuple[str | None, str]:
    """Looks for the song's tab on Songsterr, and lays the first that fits over its recording, as lay_songsterr()."""
    from zong import songsterr, tab as tabs

    artist = songs.artist(song)
    try:
        with listener.step(f"Looking for “{song}” on Songsterr…"):
            ids = songsterr.find(song, artist)
        why = f"Songsterr has no tab called “{song}”" if not ids else ""
        for song_id in ids:
            said, why = lay_songsterr(songs, song, songsterr.fetch(song_id), contour, track, listener)
            if said:
                return said, ""
    except tabs.TabError as e:
        why = str(e)[:1].upper() + str(e)[1:]
    return None, why


def sings_something_else(songs: Library, song: str, sung: melody.Melody) -> tuple[bool, str | None]:
    """Whether the words sung in a recording hardly match your takes of the song, and which of your songs they
    clearly are instead, if any."""
    unlike = zong_core.sings_another(sung.lines, song, any(t.transcript for t in songs.takes_of(song)), songs.known())
    return unlike is not None, unlike.likeliest if unlike else None


def outdated_tabs(songs: Library) -> list[str]:
    """The songs whose tab was laid over the recording by an older Zong, and can be again: it's on Songsterr, or its file is
    still there."""
    from zong import songsterr, tab as tabs

    def outdated(tab: dict) -> bool:
        source = str(tab.get("file", ""))
        return tab.get("laid") != tabs.LAID and (songsterr.song_id(source) is not None or Path(source).expanduser().is_file())

    return [song for song in sung_along(songs) if (tab := songs.original(song).tab) and outdated(tab)]


def refresh_tab(songs: Library, song: str, listener: Listener) -> None:
    """Lays a song's tab over its recording again, the same track of it. If it can't be got, the one kept stays as it is."""
    from zong import songsterr, tab as tabs

    original = songs.original(song)
    kept = original.tab or {}
    song_id = songsterr.song_id(kept["file"])
    try:
        with listener.step(f"Laying the tab of “{song}” over its recording again…"):
            found = tabs.tracks(Path(kept["file"]).expanduser()) if song_id is None else songsterr.tracks(songsterr.download(songsterr.fetch(song_id)))
            named = kept.get("track") if any(t.name == kept.get("track") for t in found) else None
            placed = tabs.place(found, original.contour, named)
    except tabs.TabError as e:
        listener.tab_words_failed(song, str(e))
        return
    if placed is None:  # the tab has changed, and no longer fits
        songs.set_tab(song, {"words": [], **kept, "laid": tabs.LAID})
        return
    keep_tab(songs, song, placed, kept["file"], "", kept.get("name"))
    if placed.words:
        listener.tab_words(song, len(placed.words))


# Singing along to it

def sung_along(songs: Library) -> list[str]:
    """The songs whose original keeps what singing along takes."""
    return [s for s in songs.songs() if songs.has_original(s) and (r := songs.original(s)) and r.sung_along]


def to_sing_along(songs: Library, song: str) -> "along.Song":
    """The song ready to sing along to, its melody in the octave your voice usually sits in, in your takes of it."""
    from zong import along

    original = songs.original(song)
    return along.Song(song, lines_shown(original), original.contour, octaves(songs, song, original),
                      original.band, original.voice, original.tab["notes"] if original.tab else None)


def octaves(songs: Library, song: str, original: lib.Original) -> int:
    """How many octaves from its singer your voice usually sits, in your takes of it."""
    from zong import along

    return along.octaves(original.contour or [], [t.melody for t in songs.takes_of(song, melody=True) if t.melody])


# Replaying a take over it

def replay_of(song: str, number: int, count: int, take: Take, original: lib.Original,
              device: str | None = None) -> "replay.Replay":
    """A take (the song's `number`th of `count`) over the song's original, which keeps its melody all through."""
    from zong import replay

    return replay.of(song, f"take {number} of {count}, recorded {feedback.when(take.path)}", take.path, take.melody,
                     original.melody, original.contour, original.tab["notes"] if original.tab else None,
                     lines_shown(original), device)


def replayed(songs: Library, started: Callable[[str, int], None]) -> "replay.Session":
    """Replaying takes from a page: any take of a song whose original keeps its melody all through; `started` is
    told the song and the take's number. The pitch tracker runs on the CPU here, as filing a take uses the GPU
    (rmvpe.pitch()): about 3 s a minute of take. A take filed without its words is laid by its melody alone:
    hearing them would take the GPU too."""
    from zong import replay

    def listed() -> list[dict]:
        return [{"title": song, "takes": [feedback.when(path) for path in paths]}
                for song, paths in songs.songs().items()
                if paths and songs.has_original(song) and (r := songs.original(song)) and r.melody and r.contour]

    def prepare(title: str, number: int) -> "replay.Replay":
        original = songs.original(title) if title in songs.songs() and songs.has_original(title) else None
        takes = songs.takes_of(title, melody=True) if original and original.melody and original.contour else []
        if not 1 <= number <= len(takes):
            raise ValueError(title)
        started(title, number)
        return replay_of(title, number, len(takes), takes[number - 1], original, device="cpu")

    def version(title: str, number: int) -> object:
        paths = songs.songs().get(title, [])
        path = paths[number - 1] if 1 <= number <= len(paths) else None
        return path, path and path.stat().st_mtime_ns, songs.original_changed(title)

    return replay.Session(listed, prepare, version)


def replay_notes(shown: "replay.Replay") -> list[str]:
    """What to know of how the melody is drawn over a take: in which key, and where the voice sits against it."""
    from zong import replay

    notes = []
    away = lambda semitones: f"{melody._semitones(abs(semitones))} {'under' if semitones < 0 else 'over'}"
    if shown.key:
        notes.append(f"Your instrument plays {away(shown.key)} the original, so the melody was shifted to match.")
    if shown.apart:
        notes.append(f"You sing the melody about {away(shown.apart)} where your instrument plays it, so it's "
                     "drawn where you sing it.")
    if abs(shown.lean) >= replay.SITS:
        notes.append(f"Your voice sits about {abs(shown.lean) * 100:.0f}¢ {'under' if shown.lean < 0 else 'over'} "
                     "the melody throughout. The page can shift the melody to match it.")
    return notes
