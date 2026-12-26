"""Microphone capture to a WAV file, with a live level meter in the terminal."""

import queue
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import numpy as np
import sounddevice as sd
from rich.console import Console
from rich.live import Live
from rich.text import Text

from zong import audio
from zong.terminal import keypress

_METER_WIDTH = 30
_QUIET_DB = -45.0  # below this counts as silence for --auto-stop
LOST_AFTER = 2.0  # seconds without any sound coming, not even silence: the microphone is gone…
WAKING = 10.0  # …but its first may take longer (a headset's, over Bluetooth)


class MicrophoneLost(Exception):
    """It was unplugged, or went flat, while a take was recorded: what came before is kept."""


def _meter(elapsed: float, db: float, auto_stop: float | None) -> Text:
    filled = int(np.clip((db + 60) / 60, 0, 1) * _METER_WIDTH)
    color = "red" if db > -1 else "yellow" if db > -9 else "green"
    minutes, seconds = divmod(int(elapsed), 60)
    text = Text.assemble(
        ("● REC ", "bold red"), f"{minutes:02d}:{seconds:02d}  ",
        ("█" * filled, color), ("░" * (_METER_WIDTH - filled), "dim"),
        ("  press any key to stop", "dim"),
    )
    if auto_stop:
        text.append(f" (or stay quiet {auto_stop:g}s)", "dim")
    return text


def capture(dest: Path, device: int | str | None, channels: int, stopped: Callable[[], bool],
            heard: Callable[[float, float], None], auto_stop: float | None = None) -> None:
    """Record from the microphone into `dest` (16-bit WAV) until `stopped()`, or Ctrl+C. `heard(seconds, db)` is told
    how long it has recorded, and how loud the last moment was. Raises MicrophoneLost, once what was recorded is written, if
    the microphone goes away."""
    rate = int(sd.query_devices(device, "input")["default_samplerate"])
    blocks: queue.Queue[np.ndarray] = queue.Queue()

    def on_audio(indata, frames, time_info, status):
        blocks.put(indata.copy())

    def write(block: np.ndarray) -> float:
        take.write(block)
        return 10 * np.log10(np.mean(block**2) + 1e-12)

    # Opened before the file, so a microphone that can't record this way leaves no empty take behind.
    stream = sd.InputStream(device=device, channels=channels, samplerate=rate, dtype="float32", callback=on_audio)
    with closing(audio.Recording(dest, channels, rate)) as take:
        started = last_sound = last_block = time.monotonic()
        heard_anything, patience, lost = False, WAKING, False
        with stream:
            try:
                while not stopped():
                    try:
                        db = write(blocks.get(timeout=0.1))
                    except queue.Empty:
                        if lost := time.monotonic() - last_block > patience:
                            break
                        continue
                    now = last_block = time.monotonic()
                    patience = LOST_AFTER
                    if db > _QUIET_DB:
                        last_sound, heard_anything = now, True
                    elif auto_stop and heard_anything and now - last_sound > auto_stop:
                        break
                    heard(now - started, db)
            except KeyboardInterrupt:
                pass
        while not blocks.empty():
            write(blocks.get_nowait())
    if lost:
        raise MicrophoneLost


def record(dest: Path, console: Console, device: int | str | None = None,
           channels: int = 1, auto_stop: float | None = None) -> None:
    """capture() until a key is pressed, with a level meter in the terminal."""
    with keypress() as pressed, Live(console=console, transient=True, refresh_per_second=15) as live:
        capture(dest, device, channels, pressed, lambda seconds, db: live.update(_meter(seconds, db, auto_stop)),
                auto_stop)
