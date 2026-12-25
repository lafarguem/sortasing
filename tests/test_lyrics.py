from conftest import SONGS, mishear

from zong import zong_core
from zong.lyrics import words


def test_words_ignores_case_punctuation_and_apostrophes():
    assert words("Don't STOP, me now!") == ["dont", "stop", "me", "now"]


def test_pairs_of_common_words_count_for_nothing():
    songs = [zong_core.Known(title="one", heard=["in the harbor"])]
    assert zong_core.matches(["in the river"], songs).ranked[0].score == 0
    assert zong_core.matches(["in the harbor"], songs).ranked[0].score == 1


def test_takes_of_the_same_song_are_told_from_others(rng):
    for _ in range(50):
        songs = [zong_core.Known(title=song, heard=mishear(text, 0.3, rng)) for song, text in SONGS.items()]
        for song, text in SONGS.items():
            found = zong_core.matches(mishear(text, 0.3, rng, keep=rng.uniform(0.4, 1)), songs)
            assert found.sure and found.ranked[0].title == song
