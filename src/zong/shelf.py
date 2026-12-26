"""What the desktop app shows of your library, ready to be sent to its window (desktop.py)."""

import hashlib
from pathlib import Path

from zong import feedback, filing, library as lib, melody, rating, originals as originals, zong_core
from zong.library import Library, Take
from zong.listener import Listener


_rated: dict[Path, tuple[tuple, feedback.Rated | None, bool]] = {}  # a take -> as of when, how it rated, sung along?
_sung_along: dict[tuple[Path, str], tuple[int | None, bool]] = {}  # a song -> as of when, and whether it can be


def songs(library: Library, marks: zong_core.Marks, at_once: bool = False) -> list[dict]:
    """Every song, with how many takes it has, when the latest was recorded, how the latest sung alone rated (or else
    the latest; None if it hasn't been yet), whether it has an original, and whether it can be sung along to. `at_once`: only with the ratings already known, reading no take."""
    return [{"title": title, "takes": len(paths), "latest": feedback.when(paths[-1]) if paths else None,
             "rating": _latest(library, title, paths, marks, at_once),
             "original": library.has_original(title), "sung": _sung(library, title)} for title, paths in library.songs().items()]


def changed(library: Library, title: str) -> dict:
    """What tells a song's takes, and its original, from what they were before a change: the phone app only gets those again."""
    takes = [(path.name, path.stat().st_mtime_ns) for path in library.songs().get(title, [])]
    return {"takes_changed": hashlib.sha256(repr(takes).encode()).hexdigest()[:16],
            "original_changed": library.original_changed(title)}


def _sung(library: Library, title: str) -> bool:
    as_of, key = library.original_changed(title), (library.root, title)
    if key not in _sung_along or _sung_along[key][0] != as_of:
        original = library.original(title)
        _sung_along[key] = as_of, bool(original and original.sung_along)
    return _sung_along[key][1]


def _latest(library: Library, title: str, paths: list[Path], marks: zong_core.Marks, at_once: bool) -> float | None:
    ratings = (_rating(library, title, path, at_once) for path in reversed(paths))
    first = found = next(ratings, None)
    while found and found[1]:  # sung along
        found = next(ratings, None)
    rated = (found or first or (None, False))[0]
    return rated.scores(marks)["overall"] if rated else None


def _rating(library: Library, title: str, path: Path, at_once: bool = False) -> tuple[feedback.Rated | None, bool]:
    """How a take rated, and whether it was sung along. It's only read again once it, or its song's original, has
    changed."""
    try:
        as_of = _as_of(library, title, path)
    except OSError:
        return None, False
    if path not in _rated or _rated[path][0] != as_of:
        if at_once:
            return None, False
        take, original = library.take(path, title), library.original(title)
        _rated[path] = as_of, feedback.rated(take.metrics, take.melody, original if original and original.melody else None), take.sung_along
    return _rated[path][1:]


def _as_of(library: Library, title: str, path: Path) -> tuple:
    return path.stat().st_mtime_ns, library.original_changed(title)


def _ratings(library: Library, title: str, paths: list[Path], listener: Listener,
             ) -> tuple[list[Take], list[feedback.Rated | None], lib.Original | None]:
    """A song's takes, how each rated, and its original. A take is only compared with it again once either has changed."""
    before = [_as_of(library, title, path) for path in paths]  # first: changed meanwhile, it's compared again the next time
    original = feedback.original_of(library, title, listener)
    takes, ratings = [], []
    for path, as_of in zip(paths, before):
        take = library.take(path, title)
        if path not in _rated or _rated[path][0] != as_of:
            _rated[path] = as_of, feedback.rated(take.metrics, take.melody, original), take.sung_along
        takes.append(take)
        ratings.append(_rated[path][1])
    return takes, ratings, original


def unrated(library: Library, title: str) -> list[Take]:
    """The takes there's something left to measure of, before song() can rate them all."""
    original = library.original(title)
    needs_melody = bool(original and original.melody)
    return [take for take in library.takes_of(title, melody=needs_melody)
            if take.metrics is None or (needs_melody and take.melody is None)]


def song(library: Library, title: str, marks: zong_core.Marks, listener: Listener) -> dict:
    """A song's takes, oldest first, with how each rated (as far as it's been measured), how each of its lines goes
    against its original's melody, and that original."""
    takes, ratings, original = _ratings(library, title, library.songs().get(title, []), listener)
    return {"title": title, "original": _original(library, title),
            "takes": [_take(library, title, number, len(takes), take, rated, original, marks)
                      for number, (take, rated) in enumerate(zip(takes, ratings), 1)],
            "lines": _lines([c for _, _, c in feedback.compared(takes, ratings)], original, marks)}


def _take(library: Library, title: str, number: int, count: int, take: Take, rated: feedback.Rated | None,
          original: lib.Original | None, marks: zong_core.Marks) -> dict:
    scores = rated.scores(marks) if rated else {}
    said = filing.report(filing.Filed(take.path, library.root, title, number, count, rated, [], original,
                                      original is not None), marks)
    return {"number": number, "recorded": feedback.when(take.path), "path": str(take.path), "file": take.path.name, "rated": rated is not None,
            "sung_along": take.sung_along,
            **{key: scores.get(key) for key in ("overall", *rating.METRICS)},
            **{key: said.get(key) for key in ("rating", "notes", "furthest", "closest")}}


def _original(library: Library, title: str) -> dict | None:
    original = library.original(title)
    if original is None:
        return None
    return {"shown": str(original), "added": f"{original.added:%Y-%m-%d}", "outdated": original.melody is None,
            "replayed": bool(original.melody and original.contour),
            "again": _again(original.file), "tab": original.tab and original.tab.get("track"),
            "tab_name": original.tab and originals.tab_name(title, original.tab),
            "tracks": (original.tab or {}).get("tracks") or [],
            "contour": bool(original.contour)}


def _again(source: str) -> dict | None:
    """What sets the original again, if the recording it was made from can still be got."""
    if source.startswith(("https://", "http://")):
        return {"link": source}
    return {"file": source} if Path(source).expanduser().is_file() else None


def _lines(comparisons: list[melody.Comparison], original: lib.Original | None, marks: zong_core.Marks,
           ) -> list[dict]:
    """Each line of the song, as the latest takes compared with its original sang it."""
    if not comparisons:
        return []
    histories = melody.history(comparisons, original.melody)
    off = {id(h) for h in melody.often_off(histories, most=len(histories))}
    close = {id(h) for h in melody.closest_across(histories)}
    return [{"text": h.text, "off": f"{h.distance:.0f}¢", "lean": feedback.lean(h.typical), "takes": len(h.compared),
             "kind": "off" if id(h) in off else "close" if id(h) in close else ""} for h in histories]

