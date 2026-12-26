"""A song's melody as written in a tab, to sing along to (along.py) in place of the melody heard in the original
recording: a singer slides into notes, bends them and adds some, so what's heard wanders; the tab says which notes
the song is made of. The tab comes from Songsterr (songsterr.py), or from a Guitar Pro file, as Songsterr saves them.

- A Guitar Pro file is a zip holding the score as XML (the .gp of Guitar Pro 7 and later). The older .gp3, .gp4,
  .gp5 and .gpx are other formats, not read here, nor is MIDI: it would say no more (notes and when), and a tab site
  gives the .gp.
- A tab doesn't say which of its tracks is the voice (Songsterr names it after the singer, and gives it any
  instrument), nor when the recording starts, nor always its key (a song played with a capo is often written as
  fingered, voice and all) or its exact tempo. All are found by laying each track over the melody heard in the
  recording (along.contour()), slid in time, up to 5% faster or slower, in each of the 12 keys: the track and
  the place where the most of its notes fall on the same note as the singer's, whatever the octave (core/src/tab/place.rs).
- A band without a click drifts, and the tab doesn't. Its notes then follow the singer's, a little earlier or later as the
  song goes, where that clearly does better. On 9 songs, 2 drifted, by up to 0.7 and 1.5 s: the words shown came within
  half a second of being heard for 94% and 91% of them, up from 38% and 78%. The 7 others keep the tab's own time.
- Repeats are played out as written (a section between repeat signs, the times it says, and on each time the
  alternate ending for it, from Songsterr). A Guitar Pro file with alternate endings or jumps (D.S., coda…) isn't
  read: where it goes next isn't followed here.
"""

from pathlib import Path

from zong import zong_core
from zong.along import packed

LAID = 2  # how place() does it: a tab laid otherwise is to be laid again (originals.refresh_tab())


class TabError(Exception):
    pass


def tracks(path: Path) -> list[zong_core.Track]:
    """The tracks of a Guitar Pro file, each as the notes it plays one at a time (of several at once, the highest)."""
    try:
        return zong_core.guitar_pro(path.read_bytes())
    except OSError as e:
        raise TabError(f"it can't be opened ({e.strerror})") from None
    except zong_core.Unusable as e:  # pyright: ignore[reportGeneralTypeIssues] (generated)
        raise TabError(str(e)) from None


def place(found: list[zong_core.Track], contour: list[float | None], named: str | None = None) -> zong_core.Placed | None:
    """The track that is the voice, laid over the recording whose singer's melody is `contour` (along.contour()): in time
    with it, in its key, and in the octave nearest the singer's. `named`: only the tracks with that in their name (raises
    TabError if none has). None if no track fits."""
    try:
        return zong_core.place(found, packed(contour), named)
    except zong_core.Unusable as e:  # pyright: ignore[reportGeneralTypeIssues] (generated)
        raise TabError(str(e)) from None
