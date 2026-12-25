from datetime import datetime

import numpy as np
import pytest
from conftest import SONGS, add_take, mishear

from zong import audio
from zong.library import Library, is_confident
from zong.melody import Melody


def test_playing_bounds_trim_silence_but_ignore_clicks(tone):
    samples = audio.load(tone).copy()
    samples[int(0.5 * audio.SAMPLE_RATE)] = 0.9  # a key click before playing starts
    start, end = audio.playing_bounds(samples)
    # 1.5 s are kept on either side of the playing, from 2 to 7 s.
    assert start == pytest.approx(0.5, abs=0.3) and end == pytest.approx(8.5, abs=0.3)


def test_filed_takes_are_recognized_and_follow_their_folder(tmp_path, tone, rng):
    songs = Library(tmp_path / "lib")
    when = datetime(2026, 9, 21, 18, 30)
    ids = {song: number for number, song in enumerate(SONGS, 1)}
    for song, text in SONGS.items():
        add_take(songs, tone, song, 2, 7, when, mishear(text, 0.3, rng), genius_id=ids[song])

    new_take = mishear(SONGS["Winter Town"], 0.3, rng, keep=0.6)
    ranked = songs.match(new_take)
    assert ranked[0][0] == "Winter Town" and is_confident(new_take, ranked)
    assert songs.song_for_genius_id(ids["Winter Town"]) == "Winter Town"
    assert songs.find_song("winter  town") == "Winter Town"

    # Moving a take in Finder re-files it: its lyrics now count for the new folder.
    (tmp_path / "lib" / "Winter Town" / "2026-09-21_18-30.mp3").rename(tmp_path / "lib" / "Snow Song.mp3")
    (tmp_path / "lib" / "Snow Song").mkdir()
    (tmp_path / "lib" / "Snow Song.mp3").rename(tmp_path / "lib" / "Snow Song" / "2026-09-21_18-30.mp3")
    assert songs.match(new_take)[0][0] == "Snow Song"


def test_same_minute_takes_dont_overwrite(tmp_path, tone):
    songs = Library(tmp_path)
    when = datetime(2026, 9, 21, 18, 30)
    first = add_take(songs, tone, "Song", 0, 9, when, [])
    second = add_take(songs, tone, "Song", 0, 9, when, [])
    lossless = add_take(Library(tmp_path, "m4a"), tone, "Song", 0, 9, when, [])
    assert (first.name, second.name, lossless.name) == ("2026-09-21_18-30.mp3", "2026-09-21_18-30_2.mp3",
                                                         "2026-09-21_18-30_3.m4a")


def test_unrecognizable_takes_go_to_unsorted(tmp_path, tone):
    songs = Library(tmp_path)
    dest = add_take(songs, tone, None, 0, 9, datetime(2026, 1, 1), ["mm"])
    assert dest.parent.name == "Unsorted" and songs.songs() == {} and songs.unsorted() == [dest]
    assert not is_confident(["mm"], songs.match(["mm"]))


def test_a_takes_melody_is_kept_in_it_and_read_only_when_asked(tmp_path, tone):
    from test_melody import REFERENCE

    songs = Library(tmp_path)
    add_take(songs, tone, "Song", 0, 9, datetime(2026, 1, 1), [], melody=REFERENCE)
    assert songs.takes_of("Song")[0].melody is None  # it's long: recognizing a song doesn't need it
    assert songs.takes_of("Song", melody=True)[0].melody == REFERENCE


def test_a_songs_reference_moves_with_its_folder(tmp_path, tone):
    from test_melody import REFERENCE

    songs = Library(tmp_path)
    add_take(songs, tone, "Song", 0, 9, datetime(2026, 1, 1), [])
    songs.set_reference("Song", REFERENCE, "~/Music/original.mp3")
    (tmp_path / "Song").rename(tmp_path / "Renamed")
    reference = songs.reference("Renamed")
    assert reference.melody == REFERENCE and reference.file == "~/Music/original.mp3"
    assert list(songs.songs()) == ["Renamed"] and songs.takes_of("Renamed")  # the reference isn't a take
    assert songs.remove_reference("Renamed") and songs.reference("Renamed") is None
    assert not songs.remove_reference("Renamed")


def test_a_recording_is_dated_by_what_it_says_of_itself(tmp_path):
    from conftest import recording

    memo = recording(tmp_path, "memo.m4a", seconds=1, when="2026-03-01T10:20:30Z")
    assert audio.recorded_at(memo) == datetime.fromisoformat("2026-03-01T10:20:30+00:00").astimezone().replace(tzinfo=None)
    undated = recording(tmp_path, "undated.wav", seconds=1)
    assert abs((audio.recorded_at(undated) - datetime.now()).total_seconds()) < 60


def test_a_song_added_before_its_first_take(tmp_path, tone):
    library = Library(tmp_path / "lib")
    assert library.add_song("Harbor Lights", "The Originals") == "Harbor Lights"
    assert library.add_song("harbor lights") == "Harbor Lights"  # the one there
    assert library.songs() == {"Harbor Lights": []} and library.artist("Harbor Lights") == "The Originals"
    for name in ("", "  ", "unsorted", "..."):
        with pytest.raises(ValueError):
            library.add_song(name)

    lines = SONGS["Harbor Lights"].split(" / ")
    assert library.match(lines) == []
    library.set_reference("Harbor Lights", Melody(lines, [], [], None), "original.mp3")
    assert is_confident(lines, library.match(lines))  # by its reference's lyrics
    library.add_take(library.encode(tone, 2, 7), "Harbor Lights", datetime(2026, 6, 1, 20, 0), ["something else"])
    assert library.match(lines)[0][1] < 0.1  # then by its takes' own
    assert library.artist("Harbor Lights") == "The Originals"


def test_only_a_song_with_nothing_of_yours_in_it_is_removed(tmp_path):
    library = Library(tmp_path / "lib")
    library.add_song("Harbor Lights", "The Originals")
    (tmp_path / "lib" / "Harbor Lights" / "chords.txt").write_text("G D")
    assert not library.remove_song("Harbor Lights") and library.artist("Harbor Lights") == "The Originals"
    (tmp_path / "lib" / "Harbor Lights" / "chords.txt").unlink()
    assert library.remove_song("Harbor Lights") and library.songs() == {}
    assert not library.remove_song("Harbor Lights") and not library.remove_song("..")
