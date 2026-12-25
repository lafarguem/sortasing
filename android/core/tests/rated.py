"""Writes rated.json: what zong's Python makes of takes (made up, or those of the library named), for as_on_the_mac.rs.

    uv run python android/core/tests/rated.py [library] > android/core/tests/rated.json
"""

import json
import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np

from zong import library as lib, melody, rating
from zong.lyrics import words

rng = np.random.default_rng(7)
WORDS = "river lantern falling over silver mountain and the morning isn't waiting for a Straße naïve harbor light don't call me tomorrow".split()


def tracks():
    """Notes of a scale, more or less in tune, with vibrato, slides and silences."""
    for off, tuning in ((10, 12.0), (35, -30.0), (25, None), (5, 49.0)):
        cents, voiced = [], []
        for _ in range(40):
            note = 100 * float(rng.choice([0, 2, 4, 5, 7, 9, 11]) + 12 * rng.integers(-2, 1)) + (tuning or 20) + rng.normal(0, off)
            long = int(rng.integers(8, 60))
            cents += list(note + 25 * np.sin(np.arange(long) / 3) + rng.normal(0, 4, long)) + [0.0] * int(rng.integers(0, 6))
            voiced += [True] * long + [False] * (len(cents) - len(voiced) - long)
        track = rating.Track(440 * 2 ** (np.array(cents) / 1200), np.array(voiced, float), tuning, 0.01)
        off, lean = rating._pitch(track)
        yield {"cents": track.cents.round(6).tolist(), "voiced": voiced, "tuning": tuning, "off": off, "lean": lean,
               "held": rating.held_stretches(track.cents, track.voiced, 0.01, 0.1)}


def made_up():
    """A reference, and takes of it: misheard, moved to another key, with lines left out."""
    lines = [" ".join(rng.choice(WORDS, 7)) for _ in range(12)]

    def sung(shift, off, wrong, instrument, order):
        heard, timed, notes, chords, at = [], [], [], [], 0.0
        for n in order:
            heard.append(lines[n])
            for i, word in enumerate(words(lines[n])):
                if rng.random() < wrong:
                    word = word[:-1] + "x"
                timed.append((word, round(at, 2), round(at + 0.4, 2), len(heard) - 1))
                for k in range(1 + i % 2):
                    notes.append((round(at + 0.2 * k, 2), round(at + 0.2 * k + 0.18, 2), round(float((3 * n + 5 * i + 2 * k) % 12 + shift + rng.normal(off, 0.2)), 3)))
                chord = np.roll(np.eye(12)[n % 12] + np.eye(12)[(n + 4) % 12] + np.eye(12)[(n + 7) % 12], shift) + rng.random(12) / 5
                chords.append((chord / np.linalg.norm(chord)).round(3).tolist())
                at += 0.45
            at += 1
        return melody.Melody(heard, timed, notes, chords if instrument else None)

    reference = sung(0, 0, 0, True, range(12))
    takes = [sung(0, -0.4, 0.2, True, range(12)), sung(3, 0.1, 0.1, True, [4, 5, 6, 0, 1]), sung(5, 0, 0.3, False, range(12)),
             sung(7, 0, 0, True, [2, 2, 3, 4]), sung(0, 0, 0, True, [1])]
    yield reference, takes


def of(root):
    songs = lib.Library(Path(root))
    for song in songs.songs():
        if (reference := songs.reference(song)) and reference.melody:
            yield reference.melody, [take.melody for take in songs.takes_of(song, melody=True) if take.melody]


def matching(root):
    if root:
        songs = lib.Library(Path(root))
        known = {song: [t.transcript for t in songs.takes_of(song)] for song in songs.songs()}
        heard = [t.transcript.split("\n") for t in songs.takes()]
        for song in known:
            if not any(known[song]) and (reference := songs.reference(song)) and reference.melody:
                known[song] = reference.melody.lines
    else:
        known = {f"Song {n}": [" ".join(rng.choice(WORDS, 30))] for n in range(5)}
        heard = [known["Song 2"][0].split(".")[:1], [known["Song 4"][0][:40]], ["♪"], ["River  LANTERN’s", "don’t call"]]
    for lines in heard:
        pairs = lib.bigrams(words(" ".join(lines)))
        ranked = sorted(((song, lib.containment(pairs, set().union(*(lib.bigrams(words(text)) for text in texts)) if texts else set()))
                         for song, texts in known.items()), key=lambda s: s[1], reverse=True)
        yield {"lines": lines, "ranked": ranked, "sure": lib.is_confident(lines, ranked)}, known


root = sys.argv[1] if len(sys.argv) > 1 else None
songs = []
for reference, takes in (of(root) if root else made_up()):
    songs.append({"reference": asdict(reference), "takes": [
        {"take": asdict(take), "comparison": (c := melody.compare(take, reference)) and {**asdict(c), "typical": c.typical, "where": c.where}} for take in takes]})
matched = list(matching(root))
scored = [(p, t, m, rating.scores(rating.Metrics(p, t), melody_cents=m)) for p, t, m in
          ((20, 0.03, None), (20, 0.03, 60), (None, 0.02, None), (None, None, None), (50, None, None), (5, 0.001, 5))]
json.dump({"tracks": list(tracks()), "songs": songs, "known": matched[0][1], "matched": [m for m, _ in matched], "scored": scored},
          sys.stdout, ensure_ascii=False, separators=(",", ":"))
