"""What the desktop app shows of your library, ready to be sent to its window (desktop.py)."""

from pathlib import Path

from zong import feedback, filing, library as lib, melody, rating, references as refs
from zong.library import Library, Take
from zong.listener import Listener


_rated: dict[Path, tuple[tuple, feedback.Rated | None]] = {}  # a take -> as of when, and how it rated
_sung_along: dict[tuple[Path, str], tuple[int | None, bool]] = {}  # a song -> as of when, and whether it can be


def songs(library: Library, references: rating.References, at_once: bool = False) -> list[dict]:
    """Every song, with how many takes it has, when the latest was recorded and how it rated (None if it hasn't been
    yet), whether it has a reference, and whether it can be sung along to. `at_once`: only with the ratings already known, reading no take."""
    return [{"title": title, "takes": len(paths), "latest": feedback.when(paths[-1]) if paths else None,
             "rating": _rating(library, title, paths[-1], references, at_once) if paths else None,
             "reference": library.has_reference(title), "sung": _sung(library, title)} for title, paths in library.songs().items()]


def _sung(library: Library, title: str) -> bool:
    as_of, key = library.reference_changed(title), (library.root, title)
    if key not in _sung_along or _sung_along[key][0] != as_of:
        reference = library.reference(title)
        _sung_along[key] = as_of, bool(reference and reference.sung_along)
    return _sung_along[key][1]


def _rating(library: Library, title: str, path: Path, references: rating.References, at_once: bool = False) -> float | None:
    """How a take rated overall. It's only read again once it, or its song's reference, has changed."""
    try:
        as_of = _as_of(library, title, path)
    except OSError:
        return None
    if path not in _rated or _rated[path][0] != as_of:
        if at_once:
            return None
        take, reference = library.take(path, title), library.reference(title)
        _rated[path] = as_of, feedback.rated(take.metrics, take.melody, reference if reference and reference.melody else None)
    rated = _rated[path][1]
    return rated.scores(references)["overall"] if rated else None


def _as_of(library: Library, title: str, path: Path) -> tuple:
    return path.stat().st_mtime_ns, library.reference_changed(title)


def _ratings(library: Library, title: str, paths: list[Path], listener: Listener,
             ) -> tuple[list[Take], list[feedback.Rated | None], lib.Reference | None]:
    """A song's takes, how each rated, and its reference. A take is only compared with it again once either has changed."""
    before = [_as_of(library, title, path) for path in paths]  # first: changed meanwhile, it's compared again the next time
    reference = feedback.reference_of(library, title, listener)
    takes, ratings = [], []
    for path, as_of in zip(paths, before):
        take = library.take(path, title)
        if path not in _rated or _rated[path][0] != as_of:
            _rated[path] = as_of, feedback.rated(take.metrics, take.melody, reference)
        takes.append(take)
        ratings.append(_rated[path][1])
    return takes, ratings, reference


def unrated(library: Library, title: str) -> list[Take]:
    """The takes there's something left to measure of, before song() can rate them all."""
    reference = library.reference(title)
    needs_melody = bool(reference and reference.melody)
    return [take for take in library.takes_of(title, melody=needs_melody)
            if take.metrics is None or (needs_melody and take.melody is None)]


def song(library: Library, title: str, references: rating.References, listener: Listener) -> dict:
    """A song's takes, oldest first, with how each rated (as far as it's been measured), how each of its lines goes
    against its reference melody, and that reference."""
    takes, ratings, reference = _ratings(library, title, library.songs().get(title, []), listener)
    return {"title": title, "reference": _reference(library, title),
            "takes": [_take(library, title, number, len(takes), take, rated, reference, references)
                      for number, (take, rated) in enumerate(zip(takes, ratings), 1)],
            "lines": _lines([c for _, _, c in feedback.compared(takes, ratings)], reference, references)}


def _take(library: Library, title: str, number: int, count: int, take: Take, rated: feedback.Rated | None,
          reference: lib.Reference | None, references: rating.References) -> dict:
    scores = rated.scores(references) if rated else {}
    said = filing.report(filing.Filed(take.path, library.root, title, number, count, rated, [], reference,
                                      reference is not None), references)
    return {"number": number, "recorded": feedback.when(take.path), "path": str(take.path), "rated": rated is not None,
            **{key: scores.get(key) for key in ("overall", *rating.METRICS)},
            **{key: said.get(key) for key in ("rating", "notes", "furthest", "closest")}}


def _reference(library: Library, title: str) -> dict | None:
    reference = library.reference(title)
    if reference is None:
        return None
    return {"shown": str(reference), "added": f"{reference.added:%Y-%m-%d}", "outdated": reference.melody is None,
            "replayed": bool(reference.melody and reference.contour),
            "again": _again(reference.file), "tab": reference.tab and reference.tab.get("track"),
            "tab_name": reference.tab and refs.tab_name(title, reference.tab),
            "tracks": (reference.tab or {}).get("tracks") or [],
            "contour": bool(reference.contour)}


def _again(source: str) -> dict | None:
    """What sets the reference again, if the recording it was made from can still be got."""
    if source.startswith(("https://", "http://")):
        return {"link": source}
    return {"file": source} if Path(source).expanduser().is_file() else None


def _lines(comparisons: list[melody.Comparison], reference: lib.Reference | None, references: rating.References,
           ) -> list[dict]:
    """Each line of the song, as the latest takes compared with its reference sang it."""
    if not comparisons:
        return []
    histories = melody.history(comparisons, reference.melody)
    off = {id(h) for h in melody.often_off(histories, most=len(histories))}
    close = {id(h) for h in melody.closest_across(histories)}
    return [{"text": h.text, "off": f"{h.distance:.0f}¢", "lean": feedback.lean(h.typical), "takes": len(h.compared),
             "kind": "off" if id(h) in off else "close" if id(h) in close else ""} for h in histories]

