"""Local lyrics transcription with Whisper on Apple Silicon (MLX)."""

import functools
import os
import sys
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import numpy as np

from zong import zong_core

MODEL = os.environ.get("ZONG_WHISPER_MODEL", "mlx-community/whisper-large-v3-turbo")


@dataclass
class Word:
    text: str  # as lyrics.words() writes it: lowercase, without punctuation ("dont")
    start: float  # seconds into the samples transcribed
    end: float


@dataclass
class Line:
    text: str  # as heard
    words: list[Word]


@functools.cache
def model():
    """Whisper, opened once: mlx_whisper keeps the last one it's asked for."""
    import mlx.core as mx
    import mlx_whisper  # noqa: F401 (slow to import, so only when a take needs it)

    return sys.modules["mlx_whisper.transcribe"].ModelHolder.get_model(MODEL, mx.float16)


class _Bar:
    """What mlx_whisper moves on as it goes: a tqdm bar, which it has no other way to tell its progress than."""

    def __init__(self, progress: Callable[[float], None], total: int):
        self._progress, self._total, self._done = progress, total, 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def update(self, frames: int) -> None:
        self._done += frames
        self._progress(self._done / self._total)


@contextmanager
def _telling(progress: Callable[[float], None] | None):
    if progress is None:
        yield
        return
    module: Any = sys.modules["mlx_whisper.transcribe"]  # not mlx_whisper.transcribe, which is the function
    before, module.tqdm = module.tqdm, SimpleNamespace(tqdm=lambda total, **_: _Bar(progress, total))
    try:
        yield
    finally:
        module.tqdm = before


def transcribe(samples: np.ndarray, language: str | None = None,
               progress: Callable[[float], None] | None = None) -> list[Line]:
    """The sung lines Whisper hears in 16 kHz mono samples, with when each word is sung. `progress` is told how much of
    them is done, from 0 to 1, every half a minute of them."""
    import mlx.core as mx
    import mlx_whisper  # slow to import, so only when a take needs it

    # A line that decodes badly is decoded again, sampling at random: seeded, so that the same take is always
    # heard the same way (and rated the same). Unseeded, one take read 87¢ or 125¢ off the melody from one run
    # to the next.
    mx.random.seed(0)
    # No filtering on Whisper's compression ratio: a sung chorus repeats just like a
    # hallucination loop does, and repeated lines don't skew matching anyway.
    with _telling(progress):
        result = mlx_whisper.transcribe(
            samples, path_or_hf_repo=MODEL, language=language,
            condition_on_previous_text=False,  # stops one misheard line from snowballing
            word_timestamps=True,  # to tell which note is sung on which word (melody.py)
        )
    segments: Any = result["segments"]
    said = [zong_core.Said(text=line["text"], words=[
        zong_core.SaidWord(text=word["word"], start=float(word["start"]), end=float(word["end"])) for word in line.get("words", [])])
        for line in segments]
    return [Line(line.text, [Word(word.text, word.start, word.end) for word in line.words]) for line in zong_core.sung(said)]
