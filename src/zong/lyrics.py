"""Text helpers for comparing transcribed lyrics. Which song they're of is told by the core (core/src/lyrics.rs)."""

from zong import zong_core


def words(text: str) -> list[str]:
    """Lowercase, without punctuation or apostrophes: "Don't" is "dont"."""
    return zong_core.words(text)
