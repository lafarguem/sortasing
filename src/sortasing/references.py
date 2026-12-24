"""A song's reference: the recording its takes are rated against, with its lyrics and its tab, and what they're for,
singing along to it (along.py) and replaying a take over it (replay.py)."""

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from sortasing import audio, feedback, genius, library as lib, melody, models, rating
from sortasing.library import Library, Take
from sortasing.listener import Listener

if TYPE_CHECKING:
    from sortasing import along, isolate, replay, songsterr

MIN_WORDS = 20  # fewer words heard in a reference recording, and there's no melody to follow
TRACK_HINT = ": --track picks a track by its name instead"  # in what keep_tab() says, for the terminal
RECENT_REGISTER = 5  # where your voice sits, to sing along, is judged on your latest takes of the song


class TooFewWords(Exception):
    """There isn't enough singing in a recording to follow its melody."""

    def __init__(self, words: int):
        super().__init__(f"only {words} words heard")
        self.words = words


# The recording

def follow(recording: Path, language: str | None, listener: Listener) -> tuple[melody.Melody, list, "isolate.Stems"]:
    """A reference recording's melody (see melody.extract()), its singer's pitch all through (along.contour()) and
    its stems, all timed alike. Raises audio.AudioError, or TooFewWords."""
    from sortasing import along, isolate, transcribe

    with listener.step("Listening to the recording…"):
        samples = audio.load(recording)
        start, end = audio.playing_bounds(samples)
    if end <= start:
        start, end = 0.0, len(samples) / audio.SAMPLE_RATE
    with models.using:
        with listener.step("Separating the voice from the instruments…"):
            stems = isolate.separate(recording, start, end - start)
        with listener.step("Transcribing the lyrics…"):
            lines = transcribe.transcribe(stems.vocals_16k(), language)
        with listener.step("Following the melody…"):
            track = rating.pitch_track(stems)
            sung = melody.extract(stems, lines, track)
    if len(sung.words) < MIN_WORDS:
        raise TooFewWords(len(sung.words))
    return sung, along.contour(track), stems


def keep(songs: Library, song: str, sung, contour, stems, source: str, shown: str, title: str | None,
         genius_token: str | None, listener: Listener) -> None:
    """Keeps a recording followed (follow()) as the song's reference, and gets its lyrics from Genius."""
    with listener.step("Keeping the recording to sing along to…"):
        songs.set_reference(song, sung, source, title, contour, stems)
    listener.reference_kept(song, shown, len(sung.lines),
                            sum(t.melody is None for t in songs.takes_of(song, melody=True)))
    write_lyrics(songs, song, genius_token, listener)


# Its lyrics

def write_lyrics(songs: Library, song: str, token: str | None, listener: Listener) -> None:
    """Gets the song's lyrics from Genius, to show while singing along instead of the words heard in its
    reference recording, and times them in it (along.written()). Only for a song Genius recognized a take of."""
    reference, genius_id = songs.reference(song), songs.genius_id(song)
    if genius_id is None or reference is None or reference.melody is None:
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
    """Times the song's written lyrics (`lyrics`, just fetched, or else those kept) in its reference recording, by
    the words heard in it and those its tab writes under its notes, and keeps them. To do again when its tab
    changes. The lines timed: none if there are no lyrics, or they aren't what's sung."""
    from sortasing import along

    reference = songs.reference(song)
    lyrics = lyrics or reference.lyrics
    if not lyrics or "text" not in lyrics:
        return []
    lines = along.written(lyrics["text"], reference.melody, (reference.tab or {}).get("words")) or []
    songs.set_lyrics(song, {"from": lyrics["from"], "text": lyrics["text"], "lines": lines})
    return lines


def lines_shown(reference: lib.Reference) -> list[dict]:
    """A reference's lines, timed in its recording, as shown when singing along: its lyrics as written; else the
    words its tab writes under its notes; else the words heard."""
    from sortasing import along

    return ((reference.lyrics or {}).get("lines") or along.from_tab((reference.tab or {}).get("words") or [])
            or along.lines(reference.melody))


# Its tab

def not_the_melody(tab: str, song: str, track: str | None = None) -> str:
    if track:
        return (f"None of the tracks of {tab} named “{track}” follows the melody sung in the reference recording of "
                f"“{song}”.")
    return (f"None of the tracks of {tab} follows the melody sung in the reference recording of “{song}”: is it a tab "
            "of this song, with its melody?")


def keep_tab(songs: Library, song: str, placed, source: str, shown: str) -> str:
    """Keeps a tab laid over the song's recording (tab.Placed), from `source` (a file, a link): what to say."""
    songs.set_tab(song, {"file": source, "track": placed.track.name, "notes": [list(n) for n in placed.notes],
                         "share": round(placed.share, 3), "key": placed.key, "tracks": placed.tracks or [],
                         "words": placed.words or []})
    time_lyrics(songs, song)  # by the words under the tab's notes, if it writes them
    key = "" if not placed.key else (f", written {abs(placed.key)} semitone{'' if abs(placed.key) == 1 else 's'} "
                                     f"{'under' if placed.key > 0 else 'over'} the recording (a capo?)")
    close = "" if not placed.close else (f" “{placed.close}” fit nearly as well{TRACK_HINT}.")
    return (f"Singing along to “{song}” now goes by the {len(placed.notes)} notes of “{placed.track.name}” in "
            f"{shown}{key}.{close}")


def lay_songsterr(songs: Library, song: str, tab: "songsterr.Song", contour: list, track: str | None,
                  listener: Listener) -> tuple[str | None, str]:
    """Downloads a tab from Songsterr and lays it over the song's recording: what to say if it was kept (else
    None), and why not. Raises tab.TabError."""
    from sortasing import along, songsterr
    from sortasing import tab as tabs

    shown = f"Songsterr's tab of “{tab.title}”" + (f" by {tab.artist}" if tab.artist else "")
    listener.tab_found(shown)
    with listener.step("Downloading its tracks from Songsterr…"):
        found = songsterr.download(tab)
    with listener.step("Finding the melody in the tab…"):
        placed = tabs.place(tabs.timed(songsterr.score(found)), contour, along.CONTOUR_HOP, track)
    if placed is None:
        return None, not_the_melody(shown, song, track)
    return keep_tab(songs, song, placed, tab.url or f"songsterr:{tab.id}", shown), ""


def find_on_songsterr(songs: Library, song: str, contour: list, track: str | None,
                      listener: Listener) -> tuple[str | None, str]:
    """Looks for the song's tab on Songsterr, and lays the first that fits over its recording, as lay_songsterr()."""
    from sortasing import songsterr
    from sortasing import tab as tabs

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
    ranked = songs.match(sung.lines)
    likeliest = ranked[0][0] if lib.is_confident(sung.lines, ranked) else None
    matches = dict(ranked).get(song, 0.0) >= lib.MATCH_SCORE or not any(t.transcript for t in songs.takes_of(song))
    return not matches, likeliest if likeliest != song else None


def refresh_tabs(songs: Library, listener: Listener) -> None:
    """Gets again the tabs from Songsterr that were kept before Sortasing read the words under their notes."""
    from sortasing import along, songsterr
    from sortasing import tab as tabs

    for song in sung_along(songs):
        reference = songs.reference(song)
        kept = reference.tab or {}
        song_id = songsterr.song_id(str(kept.get("file", "")))
        if song_id is None or "words" in kept:
            continue
        try:
            with listener.step(f"Getting the words of Songsterr's tab of “{song}”…"):
                tab = songsterr.fetch(song_id)
                found = tabs.timed(songsterr.score(songsterr.download(tab)))
                named = kept.get("track") if any(t.name == kept.get("track") for t in found) else None
                placed = tabs.place(found, reference.contour, along.CONTOUR_HOP, named)
        except tabs.TabError as e:
            listener.tab_words_failed(song, str(e))
            continue
        if placed is None:  # the tab has changed, and no longer fits: the one kept stays, as it is
            songs.set_tab(song, {**kept, "words": []})
            continue
        keep_tab(songs, song, placed, kept["file"], "")
        listener.tab_words(song, len(placed.words or []))


# Singing along to it

def sung_along(songs: Library) -> list[str]:
    """The songs whose reference keeps what singing along takes."""
    return [s for s in songs.songs() if songs.has_reference(s) and (r := songs.reference(s)) and r.sung_along]


def to_sing_along(songs: Library, song: str) -> "along.Song":
    """The song ready to sing along to, its melody in the octave your voice usually sits in, in your takes of it."""
    from sortasing import along

    reference = songs.reference(song)
    sung = [t.melody for t in songs.takes_of(song, melody=True) if t.melody]
    return along.Song(song, lines_shown(reference), reference.contour,
                      along.octaves(reference.contour, along.register(sung[-RECENT_REGISTER:])),
                      reference.band, reference.voice, reference.tab["notes"] if reference.tab else None)


# Replaying a take over it

def replay_of(song: str, number: int, count: int, take: Take, reference: lib.Reference,
              device: str | None = None) -> "replay.Replay":
    """A take (the song's `number`th of `count`) over the song's reference, which keeps its melody all through."""
    from sortasing import replay

    return replay.of(song, f"take {number} of {count}, recorded {feedback.when(take.path)}", take.path, take.melody,
                     reference.melody, reference.contour, reference.tab["notes"] if reference.tab else None,
                     lines_shown(reference), device)


def replayed(songs: Library, started: Callable[[str, int], None]) -> "replay.Session":
    """Replaying takes from a page: any take of a song whose reference keeps its melody all through; `started` is
    told the song and the take's number. The pitch tracker runs on the CPU here, as filing a take uses the GPU
    (rmvpe.pitch()): about 3 s a minute of take. A take filed without its words is laid by its melody alone:
    hearing them would take the GPU too."""
    from sortasing import replay

    def listed() -> list[dict]:
        return [{"title": song, "takes": [feedback.when(path) for path in paths]}
                for song, paths in songs.songs().items()
                if paths and songs.has_reference(song) and (r := songs.reference(song)) and r.melody and r.contour]

    def prepare(title: str, number: int) -> "replay.Replay":
        reference = songs.reference(title) if title in songs.songs() and songs.has_reference(title) else None
        takes = songs.takes_of(title, melody=True) if reference and reference.melody and reference.contour else []
        if not 1 <= number <= len(takes):
            raise ValueError(title)
        started(title, number)
        return replay_of(title, number, len(takes), takes[number - 1], reference, device="cpu")

    return replay.Session(listed, prepare)


def replay_notes(shown: "replay.Replay") -> list[str]:
    """What to know of how the melody is drawn over a take: in which key, and where the voice sits against it."""
    from sortasing import replay

    notes = []
    away = lambda semitones: f"{melody._semitones(abs(semitones))} {'under' if semitones < 0 else 'over'}"  # noqa: E731
    if shown.key:
        notes.append(f"Your instrument plays {away(shown.key)} the reference, so the melody was moved to match.")
    if shown.apart:
        notes.append(f"All through, you sing the melody about {away(shown.apart)} where your instrument plays it: "
                     "it's drawn where you sing it.")
    if abs(shown.lean) >= replay.SITS:
        notes.append(f"Your voice sits about {abs(shown.lean) * 100:.0f}¢ {'under' if shown.lean < 0 else 'over'} "
                     "the melody all through: the page can move the melody there, to see each line against the "
                     "rest.")
    return notes
