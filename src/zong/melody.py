"""Rating pitch against a song's melody, taken from a recording of it (`zong reference`).

Without a reference, pitch is rated against the song's scale (rating.py), so a wrong note sung in tune
passes, and so does a whole take sung a semitone under the guitar, as long as it's in tune with itself.
With one, each note you sing is compared with the one the reference sings on the same word (by the core: core/src/compare.rs,
as on the phone):

1. The lyrics line the two up. Each line Whisper hears in your take is placed where it fits best among the
   reference's words, misheard, missing and extra words allowed (a local alignment), so verses sung in
   another order, or left out, don't throw the rest off. On an amateur's takes of a song, 84% of the words
   found their place.
2. Your instrument may play in another key than the reference (a capo moved, the song transposed to suit
   your voice). The chords under the words that matched tell which: of the reference's chords moved to
   each of the 12 keys, the one closest to yours, word by word. That was right on all 16 takes it was tried
   on, where comparing the chords over the whole song got 13. A key a fifth away (5 or 7 semitones) shares
   all but one of its notes, and the fifth rings in each note's overtones, so it can edge out the original
   one: it must beat it clearly (FIFTH_MARGIN). On takes of a song played in its original key, a fifth
   edged it out by up to 0.058 a word; a capo moved leads by 0.18 or more. The melody is moved there too,
   so you're judged against your instrument.
3. The notes you hold on each matched word (100 ms or more) are compared in order with the reference's on
   the same word: cents from its note (the nearest semitone of its own tuning), moved to your key, measured
   from your instrument's tuning. Octaves are ignored (a man and a woman sing the same melody an octave
   apart), nothing else is: a note a semitone off counts as a semitone off.
4. A line's offset is the median of its notes', so the odd misread note counts for little, but a line sung
   flat shows. How far off the take is: the median of its lines' offsets, either way. Where it sits (under
   or over): the median of the signed ones.

Against the original, a professional acoustic cover measured 12¢, with 3 lines of 22 at 60¢ or more:
the rate at which lines get misread even when they're sung right.
"""

import json
from dataclasses import dataclass

import numpy as np

from zong import zong_core
from zong.lyrics import words as _words

VERSION = 1  # bump when what's extracted changes, so that takes get re-analyzed

FAR_CENTS = round(zong_core.limits().far_cents)  # lines this far from the melody are pointed out
CLOSE_CENTS = round(zong_core.limits().close_cents)  # and so are lines this close to it
RECENT_TAKES = 8  # how the song's lines go is judged on the latest takes compared
OFTEN_OFF_CENTS = 50  # a line typically this far from the melody in those takes is pointed out (see history())
_MIN_TAKES = 3  # takes that sang a line before it's judged


@dataclass
class Melody:
    """What's kept of a take, or of a reference recording, to compare melodies."""

    lines: list[str]  # the lines as heard
    words: list[tuple[str, float, float, int]]  # (word as lyrics.words() writes it, start, end, line number)
    notes: list[tuple[float, float, float]]  # (start, end, semitones from A of the instrument's tuning)
    chords: list[list[float]] | None  # the instrument's 12 pitch classes under each word; None a cappella

    def heard(self) -> zong_core.Heard:
        """The same, for the core."""
        return zong_core.Heard(
            lines=self.lines, words=[zong_core.HeardWord(text=text, start=start, end=end, line=line) for text, start, end, line in self.words],
            notes=[zong_core.Note(start=start, end=end, pitch=pitch) for start, end, pitch in self.notes],
            chords=None if self.chords is None else np.array(self.chords, "<f4").tobytes())

    def to_json(self) -> str:
        return json.dumps({"version": VERSION, "lines": self.lines, "words": self.words, "notes": self.notes,
                           "chords": self.chords}, ensure_ascii=False, separators=(",", ":"))

    @classmethod
    def from_json(cls, text: str) -> "Melody | None":
        """None if unreadable, or extracted by an older version."""
        try:
            data = json.loads(text)
            if data["version"] != VERSION:
                return None
            return cls(data["lines"], [tuple(w) for w in data["words"]], [tuple(n) for n in data["notes"]],
                       data["chords"])
        except (ValueError, KeyError, TypeError):
            return None


Line = zong_core.Line  # one of the take's: when it `start`s, its `text`, and how many `cents` its notes are from the melody
# One of the reference's (`line`), as sung in one of the take's, from `start` to `end`. Whisper splits a take into lines its own
# way, so one of its lines may hold the end of one of the reference's and the start of the next.
Sung = zong_core.Passage
# A take against the song's reference melody: how many semitones the take is played above it (`shift`, 0-11), whether that was
# read from the chords (`by_instrument`; a cappella, it's the key the voice fits best), the `lines` compared and the reference's
# lines `sung`, in the order sung, how far the lines typically are from the melody, either way (`typical`), and where they
# typically sit (`lean`: under it if negative).
Comparison = zong_core.Comparison


def extract(stems, lines, track) -> Melody:
    """The notes held and the chords under each word, from a take's (or a reference's) separated stems,
    the lines Whisper heard in its voice (transcribe.Line) and its pitch track (rating.Track)."""
    said = [zong_core.Said(text=line.text, words=[zong_core.SaidWord(text=w.text, start=float(w.start), end=float(w.end)) for w in line.words])
            for line in lines]
    heard = zong_core.heard(stems.instrument, track.tuning, track.cents.tolist(), track.voiced.tolist(), said)
    return Melody(heard.lines, [(w.text, w.start, w.end, w.line) for w in heard.words],
                  [(round(n.start, 2), round(n.end, 2), round(n.pitch, 3)) for n in heard.notes],
                  None if heard.chords is None else
                  np.frombuffer(heard.chords, "<f4").astype(float).round(3).reshape(-1, 12).tolist())


def compare(take: Melody, reference: Melody) -> Comparison | None:
    """How the take's melody compares with the reference's, line by line; None if too few of its lines
    could be compared (not enough words matched, or notes held on them)."""
    return zong_core.compare(take.heard(), reference.heard())


def key(take: Melody, reference: Melody) -> int | None:
    """How many semitones above the reference's the take's instrument plays (0-11), read from the chords under
    the words heard as the same; None with no chords to go by (a cappella), or no such words."""
    return zong_core.key(take.heard(), reference.heard())


def transposed(comparison: Comparison) -> str | None:
    """Your instrument's key against the reference's, when it isn't the same."""
    shift = (comparison.shift + 6) % 12 - 6
    if not comparison.by_instrument or shift == 0:
        return None
    return (f"Your instrument plays {_semitones(abs(shift))} {'under' if shift < 0 else 'over'} the reference, "
            "so the melody was shifted to match.")


def side(comparison: Comparison) -> str | None:
    """"under" or "over" when most of your lines (70%, of 5 or more) sit on that side of the melody, and
    typically by 15¢ or more."""
    where, offsets = comparison.lean, np.array([line.cents for line in comparison.lines])
    if len(offsets) < 5 or abs(where) < 15 or np.mean(np.sign(offsets) == np.sign(where)) < 0.7:
        return None
    return "under" if where < 0 else "over"


def sitting(comparison: Comparison) -> str | None:
    """Where your lines sit against the melody, when most of them are on the same side."""
    where, direction = comparison.lean, side(comparison)
    if not direction:
        return None
    if abs(where) < FAR_CENTS:
        return f"Your lines sit a little {direction} the melody (about {abs(where):.0f}¢)."
    return f"Your lines sit about {_semitones(int(abs(where) / 100 + 0.5))} {direction} the melody."


def furthest(comparison: Comparison) -> list[Line]:
    """The lines furthest from the melody (FAR_CENTS or more), furthest first: 3 at most."""
    return zong_core.furthest(comparison)


def closest(comparison: Comparison) -> list[Line]:
    """The lines closest to the melody (CLOSE_CENTS or less), closest first: 3 at most."""
    return zong_core.closest(comparison)


@dataclass
class History:
    """One of the song's lines, across takes."""

    text: str  # as heard in the reference
    lines: list[int]  # the reference's lines with these words (a chorus sung the same each time is one line)
    # Where each take sang it, oldest first (None: not compared), against the melody moved to where the rest of that
    # take sits (see history()), in cents: under it if negative.
    cents: list[float | None]

    @property
    def compared(self) -> list[float]:
        return [c for c in self.cents if c is not None]

    @property
    def typical(self) -> float:
        """Where it's typically sung (the median): under the melody if negative."""
        return float(np.median(self.compared))

    @property
    def distance(self) -> float:
        """How far from the melody it's typically sung, either way."""
        return float(np.median(np.abs(self.compared)))

    @property
    def same_side(self) -> int:
        """In how many takes it was sung on the side of the melody it typically sits on."""
        return int(np.sum(np.sign(self.compared) == np.sign(self.typical)))

    @property
    def close(self) -> int:
        """In how many takes it was sung within CLOSE_CENTS of the melody."""
        return sum(abs(c) <= CLOSE_CENTS for c in self.compared)


def history(comparisons: list[Comparison], reference: Melody) -> list[History]:
    """Each of the reference's lines that any of the takes (oldest first) sang, in the reference's order, with where
    each take sang it: the median of its notes on it (of those times, if it sings it more than once), from where the
    take's lines typically sit (Comparison.lean).

    Whole takes move from one to the next: on 16 takes of a song by an amateur, from 274¢ under the melody to 24¢
    over. Where each line was against the melody itself didn't repeat between halves of those takes (a rank
    correlation of 0.08); against where the rest of its take sat, it did (0.80, and 0.60 either way). A take sung
    under throughout is told so; here, it doesn't put all its lines off."""
    key = {n: " ".join(_words(line)) for n, line in enumerate(reference.lines)}
    by_key: dict[str, History] = {}
    for n, line in enumerate(reference.lines):
        by_key.setdefault(key[n], History(line, [], [None] * len(comparisons))).lines.append(n)
    for t, comparison in enumerate(comparisons):
        offsets: dict[str, list[float]] = {}
        for passage in comparison.sung:
            offsets.setdefault(key[passage.line], []).append(passage.cents)
        for k, cents in offsets.items():
            by_key[k].cents[t] = float(np.median(cents)) - comparison.lean
    return [h for h in by_key.values() if h.compared]


def often_off(histories: list[History], most: int = 3) -> list[History]:
    """The lines sung OFTEN_OFF_CENTS or more from the melody, typically, and on that side of it in 70% of the takes
    that sang them (3 or more), furthest first. On those 16 takes, split in halves of 8 (odd and even, first and
    last), the 3 lines pointed out in each half all sat on the same side of the melody in the other half, and 8 of
    those 12 were pointed out there too."""
    off = [h for h in histories if len(h.compared) >= _MIN_TAKES and abs(h.typical) >= OFTEN_OFF_CENTS
           and h.same_side >= 0.7 * len(h.compared)]
    return sorted(off, key=lambda h: -abs(h.typical))[:most]


def closest_across(histories: list[History], most: int = 3) -> list[History]:
    """The lines sung closest to the melody, either way, by the takes that sang them (3 or more), closest first:
    those typically under OFTEN_OFF_CENTS from it, and not often off it. Less sure than often_off(): on those 16
    takes, split as there, 6 of the 12 were among the other half's, and 1 was even often off there."""
    off = often_off(histories, most=len(histories))
    close = [h for h in histories if len(h.compared) >= _MIN_TAKES and h.distance < OFTEN_OFF_CENTS
             and all(h is not o for o in off)]
    return sorted(close, key=lambda h: h.distance)[:most]


def _semitones(n: int) -> str:
    return "a semitone" if n == 1 else f"{n} semitones"
