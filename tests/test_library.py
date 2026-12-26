import subprocess
import sys
from datetime import datetime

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
    from test_melody import ORIGINAL

    songs = Library(tmp_path)
    add_take(songs, tone, "Song", 0, 9, datetime(2026, 1, 1), [], melody=ORIGINAL)
    assert songs.takes_of("Song")[0].melody is None  # it's long: recognizing a song doesn't need it
    assert songs.takes_of("Song", melody=True)[0].melody == ORIGINAL


def test_a_songs_original_moves_with_its_folder(tmp_path, tone):
    from test_melody import ORIGINAL

    songs = Library(tmp_path)
    add_take(songs, tone, "Song", 0, 9, datetime(2026, 1, 1), [])
    songs.set_original("Song", ORIGINAL, "~/Music/original.mp3")
    (tmp_path / "Song").rename(tmp_path / "Renamed")
    original = songs.original("Renamed")
    assert original.melody == ORIGINAL and original.file == "~/Music/original.mp3"
    assert list(songs.songs()) == ["Renamed"] and songs.takes_of("Renamed")  # the original isn't a take
    assert songs.remove_original("Renamed") and songs.original("Renamed") is None
    assert not songs.remove_original("Renamed")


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
    library.set_original("Harbor Lights", Melody(lines, [], [], None), "original.mp3")
    assert is_confident(lines, library.match(lines))  # by its original's lyrics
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


def test_a_song_named_in_finder_is_found_however_its_accents_are_written(tmp_path, tone):
    library = Library(tmp_path / "lib")
    (library.root / "E\u0301te\u0301").mkdir(parents=True)  # "Été", as Finder writes it
    folder, = library.songs()
    assert library.find_song("\u00c9t\u00e9") == folder and library.find_song("\u00e9T\u00c9") == folder
    assert library.add_song("\u00c9t\u00e9") == folder


def test_what_is_written_is_whole_even_if_writing_fails(tmp_path, monkeypatch):
    from zong import files

    kept, link = tmp_path / "kept.json", tmp_path / "link.json"
    kept.write_text("before")
    link.symlink_to(kept)
    files.replace_text(link, "after")
    assert kept.read_text() == "after" and link.is_symlink()

    monkeypatch.setattr(files.os, "replace", lambda *_: (_ for _ in ()).throw(OSError("full")))
    with pytest.raises(OSError):
        files.replace_text(kept, "half")
    assert kept.read_text() == "after" and sorted(p.name for p in tmp_path.iterdir()) == ["kept.json", "link.json"]


def test_a_take_cut_short_by_a_crash_waits_to_be_filed_but_not_one_still_recorded(tmp_path):
    library = Library(tmp_path / "lib")
    script = """
import sys, time
from pathlib import Path
import numpy as np
from zong.audio import Recording
take = Recording(Path(sys.argv[1]), 1, 8000)
if sys.argv[2] == "sound":
    take.write(np.full(8000, 0.3, np.float32))
print("on", flush=True)
time.sleep(60)
"""
    def recording(name, sound):
        writer = subprocess.Popen([sys.executable, "-c", script, str(library.incoming / name), sound], stdout=subprocess.PIPE)
        assert writer.stdout.readline() == b"on\n"
        return writer

    writers = [recording("2026-09-22_18-30-00.m4a.recording", "sound"), recording("2026-09-22_18-40-00.recording", "nothing")]
    library.recover()
    assert library.waiting() == [] and len(list(library.incoming.iterdir())) == 2
    for writer in writers:
        writer.kill()
        writer.wait()
    library.recover()
    take, = library.waiting()
    assert [p.name for p in library.incoming.iterdir()] == ["2026-09-22_18-30-00.m4a.wav"]
    assert abs(audio.seconds(take) - 1) < 0.01
