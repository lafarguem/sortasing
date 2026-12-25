"""Rating a take on pitch and timing, from its voice and its accompaniment (guitar, piano…).

What's measured, and stored with each take:
- pitch: how far your held notes typically are (the median) from the nearest note of the song's
  scale, in cents (1/100 of a semitone), relative to your instrument's tuning. The scale is the
  major (or relative minor) one your notes fit best. Against all 12 notes, anything over 50¢ off
  would read as closer to the next note, so random notes would average 25¢ and nothing could read
  worse; against the scale's 7, errors up to 100¢ show, and random notes land around 38¢. RMVPE tracks your voice in the recording as is: on synthetic takes it read within 1.4¢ of the
  truth, against 3-5¢ too harsh for CREPE or RMVPE on the separated voice. With vibrato, scoops
  into notes and falls off them, it still read within 2-3¢; on a real voice, it agreed with YIN
  (an unrelated pitch tracker) within 1¢ overall. When the song has a reference recording (`zong
  reference`), pitch is scored against its melody instead: see melody.py.
- timing: how much your tempo wanders, as the spread of the local tempo across the song. It
  follows the instrument's attacks (strums, piano chords); for sustained sounds with hardly any
  (organ, pads, bowed strings), it follows when the chords change instead. It catches rushing
  and dragging; not the timing of individual notes, nor stops.

It's all measured by the core (core/src/rating.rs, instrument.rs and chords.rs), as the phone app does.

Scores out of 10 are derived from those numbers with reference points (`zong init` can change
them), so they can be retuned without re-analyzing any take. They're judgment calls, not standards,
set so that professional recordings score 8-10.
"""

import json
from dataclasses import asdict, dataclass

import numpy as np

from zong import zong_core
from zong.isolate import Stems

VERSION = 2  # bump when a measurement changes, so older takes get re-analyzed
METRICS = ("pitch", "timing")

# Held notes per minute of voice: 37-98 in 40 real sung takes (with guitar), 0-14 for speech (alone
# or over a guitar); the threshold leaves both about the same margin.
SINGING_NOTES_PER_VOICE_MINUTE = 22
_MIN_VOICE_SECONDS = 5


@dataclass(frozen=True)
class References:
    """For each measurement: (value scoring 10, value scoring 0), linear in between. And how much pitch counts in
    the overall rating (timing counts for the rest)."""

    # Four professional recordings (a studio one, three acoustic covers) measured 9-17¢, and an amateur's
    # takes 6-40¢ (median 27¢). Hence 10/10 at 12¢, a little under professional level to leave room at the
    # top, and 0/10 at 38¢, where notes picked at random land, which makes 25¢ (still passable) a 5.
    pitch_cents: tuple[float, float] = (12.0, 38.0)
    # The same professional recordings measured ±0.1-2.1% (a loose, stripped-back one ±5%); on synthetic
    # takes, a steady player measured ±0% and rushing 12% over a song ±3.5%.
    tempo_spread: tuple[float, float] = (0.01, 0.06)
    # Against a reference melody (melody.py), how far your lines typically are from it: a professional cover
    # measured 12¢ against the original, so 10/10 at 15¢; 0/10 at 100¢, a whole semitone off.
    melody_cents: tuple[float, float] = (15.0, 100.0)
    pitch_weight: float = 0.6


DEFAULTS = References()


@dataclass
class Metrics:
    pitch_cents: float | None  # None: not enough singing to judge
    tempo_spread: float | None  # None: not enough strumming to judge
    # Where the held notes typically sit against the notes of the scale (the median), under them if negative.
    # None when there's no instrument to go by (a cappella), or for a take rated before it was measured.
    pitch_lean_cents: float | None = None

    def to_json(self) -> str:
        return json.dumps({**asdict(self), "version": VERSION})

    @classmethod
    def from_json(cls, text: str) -> "Metrics | None":
        """None if missing, unreadable, or measured by an older version."""
        try:
            data = json.loads(text)
        except ValueError:
            return None
        if not isinstance(data, dict) or data.get("version") != VERSION:
            return None
        return cls(data.get("pitch_cents"), data.get("tempo_spread"), data.get("pitch_lean_cents"))


def scores(m: Metrics, references: References = DEFAULTS, melody_cents: float | None = None,
           ) -> dict[str, float | None]:
    """Scores out of 10 for each metric, plus the weighted "overall". Given how far the take is from the song's
    reference melody (melody.Comparison.typical), pitch is scored on that instead of on the scale."""
    (pitch_best, pitch_worst), (melody_best, melody_worst) = references.pitch_cents, references.melody_cents
    timing_best, timing_worst = references.tempo_spread
    marks = zong_core.Marks(
        pitch_best_cents=pitch_best, pitch_worst_cents=pitch_worst, melody_best_cents=melody_best, melody_worst_cents=melody_worst,
        timing_best_percent=100 * timing_best, timing_worst_percent=100 * timing_worst, pitch_weight_percent=100 * references.pitch_weight)
    return vars(zong_core.scores(m.pitch_cents, m.tempo_spread, melody_cents, marks))


@dataclass
class Track:
    """Your voice's pitch through a take, and your instrument's tuning: what the rating and the melody
    (melody.py) both go by."""

    f0: np.ndarray  # Hz, one estimate every hop_seconds
    confidence: np.ndarray  # 0-1
    tuning: float | None  # the instrument's, in cents from A440; None when there's none (a cappella)
    hop_seconds: float

    @property
    def cents(self) -> np.ndarray:
        return 1200 * np.log2(np.maximum(self.f0, 1.0) / 440)

    @property
    def voiced(self) -> np.ndarray:
        return self.confidence > 0.5


def pitch_track(stems: Stems) -> Track:
    """RMVPE reads the voice from the take as recorded (see the pitch notes at the top)."""
    from zong import rmvpe

    f0, confidence = rmvpe.pitch(stems.mix_16k())
    return Track(f0, confidence, stems.instrument.tuning(), rmvpe.HOP_SECONDS)


def analyze(stems: Stems, track: Track | None = None) -> Metrics:
    track = track or pitch_track(stems)
    pitch = zong_core.pitch(track.cents.tolist(), track.voiced.tolist(), track.tuning)
    return Metrics(pitch and pitch.off, stems.instrument.tempo_spread(), pitch and pitch.lean)


def held_stretches(track: Track, min_seconds: float = 0.2) -> list[tuple[int, int]]:
    """Where notes are held for `min_seconds` or more: (first moment, the one after the last) of each. Slides between
    notes are left out, vibrato isn't."""
    return [(start, end) for start, end in zong_core.held(track.cents.tolist(), track.voiced.tolist(), min_seconds)]


def sings(samples: np.ndarray) -> bool:
    """Whether someone sings in these 16 kHz samples (the playing part of a recording), judged on its
    middle three minutes. Singing holds its notes, speech glides from pitch to pitch: so it counts the
    notes held 200 ms or more, per minute that a voice is heard (however long the instrument plays alone).
    RMVPE reads the voice straight from the recording, in about a second per minute."""
    from zong import rmvpe

    rate = 16_000
    middle = samples[max(0, len(samples) // 2 - 90 * rate): len(samples) // 2 + 90 * rate]
    f0, confidence = rmvpe.pitch(middle)
    track = Track(f0, confidence, None, rmvpe.HOP_SECONDS)
    voice_minutes = track.voiced.sum() * rmvpe.HOP_SECONDS / 60
    if voice_minutes < _MIN_VOICE_SECONDS / 60:  # an instrument alone, or hardly a word
        return False
    return len(held_stretches(track)) / voice_minutes >= SINGING_NOTES_PER_VOICE_MINUTE
