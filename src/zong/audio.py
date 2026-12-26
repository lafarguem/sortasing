"""Decoding, encoding and silence trimming, all through ffmpeg."""

import fcntl
import re
import subprocess
import tempfile
import wave
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import IO

import numpy as np
from mutagen import File, MutagenError
from mutagen.mp4 import MP4

from zong import zong_core

SAMPLE_RATE = 16_000  # what Whisper expects


class AudioError(Exception):
    pass


def _run(cmd: list[str]) -> bytes:
    try:
        return subprocess.run(cmd, capture_output=True, check=True).stdout
    except FileNotFoundError:
        raise AudioError("ffmpeg is not installed (brew install ffmpeg)") from None
    except subprocess.CalledProcessError as e:
        raise AudioError(e.stderr.decode(errors="replace").strip()) from None


@contextmanager
def held(path: Path) -> Iterator[IO[bytes]]:
    """A new file for a recording, locked for as long as it's written: the lock goes with this process, however it ends,
    which tells a recording that's going on from one that was cut short (cut_short())."""
    with path.open("wb") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        yield file


def cut_short(path: Path) -> bool:
    """Whether nobody is writing this recording any more."""
    with path.open("rb") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True


class Recording:
    """A take being recorded, in a 16-bit WAV that can be read whatever stops it."""

    HEADER_BYTES = 44

    def __init__(self, path: Path, channels: int, rate: int):
        self._holding = held(path)
        self._file = self._holding.__enter__()
        self._wav = wave.open(self._file, "wb")  # noqa: SIM115 (closed with the recording)
        self._wav.setnchannels(channels)
        self._wav.setsampwidth(2)
        self._wav.setframerate(rate)

    def write(self, samples: np.ndarray) -> None:
        """Samples from -1 to 1."""
        self._wav.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
        self._file.flush()  # it's in the file even if Zong is killed now

    def close(self) -> None:
        try:
            self._wav.close()
        finally:
            self._holding.__exit__(None, None, None)


def load(path: Path, rate: int = SAMPLE_RATE, channels: int = 1,
         start: float = 0.0, seconds: float | None = None) -> np.ndarray:
    """Decode any audio file to float32 samples, shaped (channels, n) when channels > 1."""
    window = ["-ss", f"{start:.2f}"] + (["-t", f"{seconds:.2f}"] if seconds else [])
    out = _run(["ffmpeg", "-nostdin", "-v", "error", *window, "-i", str(path),
                "-f", "f32le", "-ac", str(channels), "-ar", str(rate), "-"])
    samples = np.frombuffer(out, np.float32)
    return samples if channels == 1 else samples.reshape(-1, channels).T.copy()


def seconds(path: Path) -> float:
    """How long a recording says it is; 0 if it can't be read."""
    try:
        return File(path).info.length
    except (MutagenError, OSError, AttributeError):  # AttributeError: File() gives None for what it doesn't know
        return 0.0


def playing_bounds(samples: np.ndarray) -> tuple[float, float]:
    """Start and end (seconds) of the part where you're actually playing, with a little around it. Both 0 if there's none."""
    playing = zong_core.playing_in(samples.astype("<f4").tobytes(), SAMPLE_RATE)
    return (playing.start, playing.end) if playing else (0.0, 0.0)


_CODECS = {
    ".mp3": ["-codec:a", "libmp3lame", "-q:a", "2"],  # about 190 kbps
    ".m4a": ["-codec:a", "alac", "-sample_fmt", "s16p"],  # Apple Lossless, at CD quality
}


def export(src: Path, dst: Path, start: float, end: float) -> None:
    """Encode `src` from `start` to `end` (seconds) into `dst`: an mp3, or Apple Lossless for an .m4a."""
    _run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{start:.2f}", "-t", f"{end - start:.2f}",
          "-i", str(src), "-vn", "-map_metadata", "-1", *_CODECS[dst.suffix.lower()], str(dst)])


def save_mp3(samples: np.ndarray, rate: int, dst: Path) -> None:
    """Encode mono samples into an mp3 at `dst` (about 130 kbps: to listen to, not to analyze)."""
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(rate), "-ac", "1", "-i", "pipe:0",
                        "-codec:a", "libmp3lame", "-q:a", "4", "-f", "mp3", str(dst)],
                       input=np.asarray(samples, np.float32).tobytes(), capture_output=True, check=True)
    except FileNotFoundError:
        raise AudioError("ffmpeg is not installed (brew install ffmpeg)") from None
    except subprocess.CalledProcessError as e:
        raise AudioError(e.stderr.decode(errors="replace").strip()) from None


def to_mp3(src: Path, dst: Path) -> None:
    """The same, of a recording."""
    _run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src), "-vn", "-map_metadata", "-1", "-codec:a", "libmp3lame", "-q:a", "4",
          "-f", "mp3", str(dst)])


def for_phones(take: Path) -> tuple[str, bytes]:
    """A take as a phone can play it, and what kind of file that is: Android has nothing to read Apple Lossless with."""
    if take.suffix.lower() == ".mp3":
        return "audio/mpeg", take.read_bytes()
    if MP4(take).info.codec != "alac":
        return "audio/mp4", take.read_bytes()
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "take.mp3"
        to_mp3(take, copy)
        return "audio/mpeg", copy.read_bytes()


def to_wav(src: Path, dst: Path) -> None:
    """Decode `src` into a 16-bit wav at `dst` (whatever its name), with its channels and sample rate."""
    _run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src), "-vn", "-map_metadata", "-1",
          "-codec:a", "pcm_s16le", "-f", "wav", str(dst)])


def recorded_at(path: Path) -> datetime:
    """When a file was recorded: its embedded creation time (e.g. Voice Memos), else its file date."""
    try:
        # What ffmpeg says of a file, the whole of it before each of its streams (which have dates of their own).
        said = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", str(path)], capture_output=True).stderr
        whole = said.decode(errors="replace").split("  Stream #")[0]
        if stamp := re.search(r"^ +creation_time *: (\S+)", whole, re.M):
            return datetime.fromisoformat(stamp[1].replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
    except (FileNotFoundError, ValueError):
        pass
    st = path.stat()
    return datetime.fromtimestamp(getattr(st, "st_birthtime", st.st_mtime))
