"""How takes rated: rating those that aren't yet, comparing them with their song's reference melody, and saying it
in words."""

import os
from dataclasses import dataclass
from pathlib import Path

from sortasing import library as lib, melody, models, rating
from sortasing.library import Library, Take
from sortasing.listener import Listener

BEST_YET = "your best take yet!"
UNRATED = "Not enough singing or strumming to rate this take."
ON_THE_SCALE = "Too few lines of this take matched the reference, so its pitch is rated against the scale."
ALL_CLOSE = f"No line strays {melody.FAR_CENTS}¢ or more from the melody."


@dataclass
class Rated:
    """A take's measurements, and how it compares with its song's reference melody (when the song has one,
    and enough of the take could be compared with it)."""
    metrics: rating.Metrics
    comparison: melody.Comparison | None = None

    def scores(self, references: rating.References) -> dict[str, float | None]:
        return rating.scores(self.metrics, references, self.comparison.typical if self.comparison else None)


def rated(metrics: rating.Metrics | None, sung: melody.Melody | None, reference: lib.Reference | None,
          ) -> Rated | None:
    """None for a take not rated yet."""
    if metrics is None:
        return None
    return Rated(metrics, melody.compare(sung, reference.melody) if reference and sung else None)


def reference_of(songs: Library, song: str, listener: Listener) -> lib.Reference | None:
    """The song's reference melody, if it has one that's up to date."""
    reference = songs.reference(song)
    if reference and reference.melody is None:
        listener.outdated_reference(song, reference)
        return None
    return reference


def rate(songs: Library, takes: list[Take], listener: Listener, with_melody: bool = False) -> list[Take]:
    """The takes, after rating any that haven't been rated yet, and with `with_melody`, following the melody of
    those filed before Sortasing kept it (saved, so only once). Raises models.NotDownloaded."""
    from sortasing import isolate, transcribe

    todo = [t for t in takes if t.metrics is None or (with_melody and t.melody is None)]
    if todo:
        models.check()
    for i, take in enumerate(todo, 1):
        with models.using, listener.step(f"Rating take {i} of {len(todo)} (only needed once)…"):
            stems = isolate.separate(take.path)
            needs_melody = with_melody and take.melody is None
            track = rating.pitch_track(stems) if needs_melody else None
            if take.metrics is None:
                take.metrics = rating.analyze(stems, track)
                songs.save_metrics(take.path, take.metrics)
            if needs_melody:  # the whole take transcribed again, for when each word is sung
                lines = transcribe.transcribe(stems.vocals_16k(), os.environ.get("SORTASING_LANGUAGE"))
                take.melody = melody.extract(stems, lines, track)
                songs.save_melody(take.path, take.melody)
    return takes


def rate_all(songs: Library, song: str, listener: Listener,
             ) -> tuple[list[Take], list[Rated | None], lib.Reference | None]:
    """A song's takes, oldest first, each with its rating (None if it has no measurements), against the
    song's reference melody when it has one. Raises models.NotDownloaded."""
    reference = reference_of(songs, song, listener)
    takes = rate(songs, songs.takes_of(song, melody=reference is not None), listener,
                 with_melody=reference is not None)

    def ratings() -> list[Rated | None]:
        return [rated(t.metrics, t.melody, reference) for t in takes]

    if reference is None:
        return takes, ratings(), None
    with listener.step("Comparing your takes with the reference melody…"):
        return takes, ratings(), reference


def compared(takes: list[Take], ratings: list[Rated | None]) -> list[tuple[int, Take, melody.Comparison]]:
    """The latest takes compared with the song's reference melody (melody.RECENT_TAKES at most), oldest first,
    with their numbers."""
    return [(n, t, r.comparison) for n, (t, r) in enumerate(zip(takes, ratings), 1)
            if r and r.comparison][-melody.RECENT_TAKES:]


def score_text(rated: Rated, key: str, references: rating.References, figures: bool = True) -> str:
    score = rated.scores(references)[key]
    if key == "pitch" and not figures:
        return f"pitch {score:.1f}/10"
    if key == "pitch":
        if rated.comparison:
            return (f"pitch {score:.1f}/10 ({rated.comparison.typical:.0f}¢ off the melody · "
                    f"{lean(rated.comparison.where)})")
        sits = "" if rated.metrics.pitch_lean_cents is None else f" · {lean(rated.metrics.pitch_lean_cents)}"
        return f"pitch {score:.1f}/10 ({rated.metrics.pitch_cents:.0f}¢ off{sits})"
    if key == "timing":
        return f"timing {score:.1f}/10 (tempo ±{100 * rated.metrics.tempo_spread:.1f}%)"
    return f"rated {score:.1f}/10"


def rating_parts(rated: Rated, earlier: list[Rated], references: rating.References, pitch_figures: bool = True,
                 ) -> tuple[float | None, list[str], str | None]:
    """A take's overall rating (None if it couldn't be rated), what it's made of, and how it compares with your
    best among `earlier` takes."""
    s = rated.scores(references)
    details = [score_text(rated, key, references, figures=pitch_figures or key != "pitch")
               for key in rating.METRICS if s[key] is not None]
    if s["pitch"] is None:
        details.append("pitch: not enough singing to judge")
    best = max((score for r in earlier if (score := r.scores(references)["overall"]) is not None), default=None)
    against = None if best is None or s["overall"] is None else BEST_YET if s["overall"] > best else f"your best: {best:.1f}"
    return s["overall"], details, against


def melody_points(comparison: melody.Comparison,
                  ) -> tuple[str | None, str | None, list[melody.Line], list[melody.Line]]:
    """What stands out in a take against the reference melody: your instrument's key, where your lines sit,
    and the lines furthest from it and closest to it."""
    return (melody.transposed(comparison), melody.sitting(comparison), melody.furthest(comparison),
            melody.closest(comparison))


def lean(cents: float) -> str:
    """Where notes (or lines) typically sit: "40¢ under", "12¢ over" or "centered"."""
    return "centered" if abs(cents) < 0.5 else f"{abs(cents):.0f}¢ {'under' if cents < 0 else 'over'}"


def off(line: melody.Line) -> str:
    if round(abs(line.cents)) == 0:
        return "0¢"
    return f"{abs(line.cents):.0f}¢ {'under' if line.cents < 0 else 'over'}"


def clock(seconds: float) -> str:
    return f"{int(seconds // 60)}:{int(seconds % 60):02d}"


def when(path: Path) -> str:
    """When a take was recorded, as it's shown."""
    stamp = lib.take_time(path)
    return f"{stamp:%Y-%m-%d %H:%M}" if stamp else path.stem  # a file you put there yourself
