"""Separating your voice from the instrument (guitar, piano…) with Demucs.

Whisper hears the lyrics far better in the voice alone: on synthetic takes with the guitar
6 dB louder than the voice, it caught 48% of the words from the raw mix and 98% from the
isolated voice. The rating uses the instrument part for its tuning and tempo.
"""

import functools
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from zong import audio, zong_core

MODEL = "htdemucs"
HF_REPO = "adefossez/HTDemucs"  # where Demucs fetches MODEL from


@dataclass
class Stems:
    mix: np.ndarray  # the take as recorded, mono, at `rate`
    vocals: np.ndarray
    accompaniment: np.ndarray  # everything but the voice: your instrument
    rate: int

    @functools.cached_property
    def instrument(self) -> zong_core.Instrument:
        """The accompaniment, to be measured."""
        return zong_core.Instrument(self.accompaniment.astype("<f4").tobytes(), self.rate)

    def vocals_16k(self, seconds: float | None = None) -> np.ndarray:
        """The voice as 16 kHz mono, for Whisper."""
        return self._16k(self.vocals if seconds is None else self.vocals[: int(seconds * self.rate)])

    def mix_16k(self) -> np.ndarray:
        return self._16k(self.mix)

    def _16k(self, samples: np.ndarray) -> np.ndarray:
        import torch
        from julius.resample import resample_frac

        return resample_frac(torch.from_numpy(samples), self.rate, audio.SAMPLE_RATE).numpy()


@functools.cache
def separator():
    """The model, opened once."""
    import torch
    from demucs.api import Separator

    # The Apple GPU is ~5x faster than the CPU here: ~10 s for 2½ minutes on an M4.
    # No random time shifts, so the same take always separates (and rates) the same way.
    return Separator(MODEL, device="mps" if torch.backends.mps.is_available() else "cpu", shifts=0)


def separate(src: Path, start: float = 0.0, seconds: float | None = None,
             progress: Callable[[float], None] = lambda share: None) -> Stems:
    """Split a section of the take (all of it by default) into voice and instrument. `progress` is told how much of it
    is done, from 0 to 1."""
    return separate_samples(audio.load(src, rate=separator().samplerate, channels=2, start=start, seconds=seconds),
                            separator().samplerate, progress)


def separate_samples(mix: np.ndarray, rate: int, progress: Callable[[float], None] = lambda share: None) -> Stems:
    """Split samples (mono, or channels × samples) into voice and instrument."""
    import torch
    from julius.resample import resample_frac

    demucs = separator()
    mix = np.atleast_2d(mix).astype(np.float32)
    if mix.shape[0] == 1:
        mix = np.repeat(mix, 2, axis=0)
    if rate != demucs.samplerate:
        mix = resample_frac(torch.from_numpy(mix), rate, demucs.samplerate).numpy()
    demucs.update_parameter(callback=lambda now: progress(now["segment_offset"] / now["audio_length"]))
    _, stems = demucs.separate_tensor(torch.from_numpy(mix), demucs.samplerate)
    vocals = stems.pop("vocals").mean(0)
    accompaniment = torch.stack(list(stems.values())).sum(0).mean(0)
    return Stems(mix.mean(0), vocals.numpy(), accompaniment.numpy(), demucs.samplerate)
