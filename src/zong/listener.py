"""What Zong's work tells whoever asked for it: the terminal (cli.Terminal), or an app.

Filing, rating and originals (filing.py, feedback.py, originals.py) never print and never ask: they return what
they made, raise what stopped them, and tell a Listener what happens meanwhile. This one says nothing: a front end
overrides what it shows. Every text it's given is plain. It can be called from another thread (filing.Filer).
"""

from contextlib import AbstractContextManager, nullcontext
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from zong.filing import Filed
    from zong.library import Original


class Listener:
    def step(self, doing: str) -> AbstractContextManager:
        """Something that takes a while (`doing` says what) goes on until the context ends."""
        return nullcontext()

    def progress(self, share: float) -> None:
        """How much of listening to an original is done, from 0 to 1. It's called from another thread."""

    # Filing a take

    def heard(self, lines: list[str]) -> None:
        """The lyrics transcribed: none if there weren't any."""

    def recognized(self, song: str, artist: str | None) -> None:
        """The song is clear: from Genius with its `artist`, else from your earlier takes."""

    def no_genius_token(self) -> None:
        """A song not recorded before can't be looked up."""

    def genius_failed(self, why: str) -> None:
        """Looking the lyrics up didn't work."""

    def filed(self, filed: "Filed") -> None:
        """A take was filed, and how it rated."""

    def outdated_original(self, song: str, original: "Original") -> None:
        """The song's original has to be set again: until then, its takes are rated against its scale."""

    # Filing the takes a page sends (filing.Filer)

    def filing_sent(self, recorded: datetime) -> None:
        """A take sent is being filed."""

    def asking(self) -> None:
        """The page is asked which song the take is."""

    def filing_failed(self, why: str) -> None:
        """A take sent couldn't be filed: it waits to be."""

    def deleted(self) -> None:
        """A take was deleted, as the page said to."""

    # Originals

    def original_kept(self, song: str, shown: str, lines: int, older: int) -> None:
        """The song is now rated against the melody of the recording `shown`, `lines` lines of it heard. `older` of
        its takes were filed without their melody: it's followed when they're next rated."""

    def lyrics_failed(self, song: str, why: str) -> None:
        """Genius didn't give the song's lyrics."""

    def lyrics_timed(self, song: str, lines: int, written: bool) -> None:
        """The song's lyrics from Genius were laid over its original: `lines` of them. 0 when there are none
        (`written` is False), or they aren't what's sung."""

    def tab_found(self, shown: str) -> None:
        """A tab was found on Songsterr."""

    def tab_words(self, song: str, words: int) -> None:
        """The words under the notes of the song's tab were got."""

    def tab_words_failed(self, song: str, why: str) -> None:
        """They couldn't be, nor its notes: the tab stays as it was."""
