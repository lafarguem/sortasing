"""How far listening to a recording is, told as it goes: its voice is separated, its lyrics are heard, then it's measured
(filing.py, references.py). The core reckons it (core/src/course.rs), as in the phone app."""

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from zong import models, zong_core

OFTEN = 0.5  # seconds from one time it's told to the next

# How many seconds each step takes on an M4: opening each model, if it isn't yet…
OPENING = {models.DEMUCS: 1.5, models.WHISPER: 2.5, models.RMVPE: 0.5}
SEPARATING, HEARING, MEASURING = 0.09, 0.12, 0.03  # …and for each second of the recording


class Hearing:
    def __init__(self, seconds: float, tell: Callable[[float], None], separated: bool = True):
        """`tell` is told how much is done, from 0 to 1, from another thread. Without `separated`, only the lyrics are heard."""
        self._models = list(OPENING) if separated else [models.WHISPER]
        self._opening = sum(OPENING[model] for model in self._models if not models.is_ready(model))
        self.separating, self.hearing, self.measuring = seconds * SEPARATING, seconds * HEARING, seconds * MEASURING
        self._course = zong_core.Course.of(self._opening + self.hearing + (self.separating + self.measuring if separated else 0))
        self._tell = tell

    def open(self) -> None:
        """Its first step: opens the models."""
        with self.step(self._opening):
            for model in self._models:
                models.ready(model)

    @contextmanager
    def step(self, seconds: float) -> Iterator[Callable[[float], None]]:
        """One of its steps goes on until the context ends. It may say how far it is, from 0 to 1."""
        over = threading.Event()

        def telling() -> None:
            while not over.wait(OFTEN):
                self._tell(self._course.told(seconds))

        teller = threading.Thread(target=telling, daemon=True)
        teller.start()
        try:
            yield lambda share: self._course.at(seconds, share)
        finally:
            over.set()
            teller.join()
        self._tell(self._course.over(seconds))
