"""Tuning a guitar (`zong tune`, and the Tune tab of `zong serve`'s page): pluck a string, and it says which string
of the tuning it takes it for, and how far from it you are. Nothing is recorded.

- The pitch is found as tuners find it (YIN: the shortest time after which the sound repeats itself), not by the
  tracker that follows your voice (rmvpe.py), which is made for a voice over an instrument, 20 ms at a time. A
  string alone repeats itself cleanly: a quarter of a second of one, made up with a faint fundamental and some
  noise, gave its pitch to within 2 cents, for every string of every tuning here.
- A real string is less tidy than that, and v0.11.0 kept jumping to its harmonics. Three things stand against it
  (core/src/tuner.rs): only 60 to 1500 Hz is listened to; a string with faint odd partials, which nearly repeats itself
  after half a period, isn't read an octave up; and a string plucked while another still rings isn't read as
  the low note both would be partials of. On made-up strings (bright and stiff, faint odd partials, a small
  microphone that lets little through under 200 Hz), read 20 times a second as they die away: a string alone was
  read wrong 46% of the time at worst before, and never now; with another string ringing 12 dB under, 4.5% at worst.
- The latest sound is read three times, a quarter of a second each, 75 ms apart, and the middle of what was read
  is kept: one misreading, as a string is plucked, doesn't make the needle jump.
- The string is the tuning's nearest to what's heard, unless you pick one: a new string, or one being taken to
  another tuning, starts nearer its neighbour.
- Pitch is measured from A440.
"""

import queue
import re
import time

import numpy as np

from zong import zong_core

_LIMITS = zong_core.tuner_limits()
LISTEN_SECONDS, IN_TUNE_CENTS, NEAR_CENTS = _LIMITS.seconds, _LIMITS.in_tune_cents, _LIMITS.near_cents
TUNINGS = zong_core.tunings()
_KEEP_SECONDS = 1.0  # a reading is shown this long once the string has died away
_BAR_CENTS = 50  # the bar goes from this many cents flat to this many sharp…
_BAR_CELLS = 41  # …2.5 cents a cell, the string in the middle


class UnknownTuning(Exception):
    """No tuning, or more than one, goes by that name: `matches` are the ones it could be."""

    def __init__(self, name: str, matches: list[str]):
        super().__init__(name)
        self.name, self.matches = name, matches


def find(name: str) -> zong_core.Tuning:
    """The tuning that goes by this name, or by this part of one, however it's spaced or capitalized ("dropd",
    "half step"). Raises UnknownTuning if none does, or several do."""
    def plain(text: str) -> str:
        return re.sub(r"[^a-z0-9]", "", text.lower())

    asked = plain(name)
    exact = [t for t in TUNINGS if plain(t.name) == asked]
    partial = [t for t in TUNINGS if asked and asked in plain(t.name)]
    if len(exact or partial) != 1:
        raise UnknownTuning(name, [t.name for t in partial])
    return (exact or partial)[0]


def read(samples: np.ndarray, rate: int, tuning: zong_core.Tuning, string: int | None = None) -> zong_core.Tuned | None:
    """The string ringing at the end of these samples (their last LISTEN_SECONDS): the tuning's nearest, or the one
    given. None if none is clear."""
    return zong_core.tuned(samples.astype("<f4").tobytes(), rate, tuning, string)


def advice(cents: float) -> str:
    if abs(cents) <= IN_TUNE_CENTS:
        return "in tune ✓"
    way, side = ("tune up ↑", "flat") if cents < 0 else ("tune down ↓", "sharp")
    if abs(cents) < 100:
        return f"{way} ({abs(cents):.0f}¢ {side})"
    away = round(abs(cents) / 100)
    return f"{way} ({'a semitone' if away == 1 else f'{away} semitones'} {side})"


def state(reading: zong_core.Tuned | None) -> dict | None:
    """What the phone shows of what's heard: the string, how far from it, and which way to go."""
    return reading and {"string": reading.string, "cents": round(reading.cents, 1), "advice": advice(reading.cents),
                        "heard": reading.nearest}


def _color(cents: float) -> str:
    return "green" if abs(cents) <= IN_TUNE_CENTS else "yellow" if abs(cents) <= NEAR_CENTS else "red"


def rows(tuning: zong_core.Tuning, reading: zong_core.Tuned | None, only: int | None = None, fresh: bool = True,
         microphone: str | None = None, others: bool = False) -> list:
    """What the terminal shows: the tuning's strings, the one you're on marked, and how far from it you are on a
    bar from 50¢ flat to 50¢ sharp. `only`: the string you picked; `fresh`: the string is still ringing;
    `microphone`: the one listened to, and whether there are `others` to go to."""
    from rich.text import Text

    shown = [Text.assemble(("Tuner  ", "bold"), (tuning.name, "bold cyan")), Text()]
    strings = Text("  ")
    for i, string in enumerate(tuning.strings):
        on = reading is not None and reading.string == i
        style = f"bold {_color(reading.cents)}" if on else "bold" if only == i else "dim"
        strings.append(f"{len(tuning.strings) - i} ", "dim")  # numbered as guitarists do: the 6th is the lowest
        strings.append(string, f"{style} underline" if only == i else style)
        strings.append("   ")
    shown += [strings, Text()]
    cells = ["─"] * _BAR_CELLS
    cells[_BAR_CELLS // 2] = "┼"
    if reading is None:
        shown += [Text.assemble("  ♭ ", ("".join(cells), "grey50"), " ♯"),
                  Text(f"  Pluck {'the ' + tuning.strings[only] + ' string' if only is not None else 'a string'}…", "dim")]
    else:
        color = _color(reading.cents) if fresh else "grey50"
        at = round(np.clip(reading.cents, -_BAR_CENTS, _BAR_CENTS) / _BAR_CENTS * (_BAR_CELLS // 2)) + _BAR_CELLS // 2
        cells[at] = "●"
        shown += [Text.assemble("  ♭ ", ("".join(cells), color), " ♯"),
                  Text.assemble("  ", (tuning.strings[reading.string], "bold"), "  ", (advice(reading.cents), color))]
    shown.append(Text())
    if microphone:
        shown.append(Text.assemble(("  Listening to ", "dim"), microphone, ("  (m: another microphone)" if others else "",
                                                                             "dim")))
    return shown + [Text(f"←/→ another tuning · 1-{len(tuning.strings)} only that string · 0 any string · q quits",
                         "dim")]


def run(console, tuning: zong_core.Tuning, device: int | str | None = None) -> None:
    """Tune until q, Escape or Ctrl+C: ←/→ go to another tuning, a string's number keeps to that string (6: the
    lowest), 0 goes back to whichever is nearest, and m goes to the next microphone (one that can't be listened
    to is passed over)."""
    import sounddevice as sd
    from rich.console import Group
    from rich.live import Live

    from zong import terminal

    microphone = sd.query_devices(device, "input")
    microphones = [d for d in sd.query_devices() if d["max_input_channels"] > 0]
    blocks: queue.Queue[np.ndarray] = queue.Queue()
    latest = np.zeros(0, np.float32)
    at, only, reading, read_at = TUNINGS.index(tuning), None, None, 0.0

    def listen(to: dict):
        stream = sd.InputStream(device=to["index"], channels=1, samplerate=int(to["default_samplerate"]),
                                dtype="float32", callback=lambda indata, *_: blocks.put(indata[:, 0].copy()))
        stream.start()
        return stream

    def render(now: float) -> Group:
        return Group(*rows(TUNINGS[at], reading, only, now - read_at < 0.3, microphone["name"], len(microphones) > 1))

    stream = listen(microphone)
    try:
        with terminal.keys() as next_key, Live(render(0.0), console=console, transient=True,
                                               auto_refresh=False) as live:
            try:
                while True:
                    key = next_key(timeout=0.05)
                    if key in ("q", "escape"):
                        break
                    if key in ("left", "right"):
                        at, only, reading = (at + (1 if key == "right" else -1)) % len(TUNINGS), None, None
                    elif key and key.isdigit() and int(key) <= len(TUNINGS[at].strings):
                        only, reading = (len(TUNINGS[at].strings) - int(key) if key != "0" else None), None
                    elif key == "m" and len(microphones) > 1:
                        stream.close()
                        stream = None
                        while not blocks.empty():  # what it heard isn't the next one's
                            blocks.get_nowait()
                        latest, reading = latest[:0], None
                        here = next((i for i, d in enumerate(microphones) if d["index"] == microphone["index"]), -1)
                        for step in range(1, len(microphones) + 1):  # the next that works: this one again, at worst
                            microphone = microphones[(here + step) % len(microphones)]
                            try:
                                stream = listen(microphone)
                                break
                            except sd.PortAudioError:
                                if step == len(microphones):
                                    raise
                    rate = int(microphone["default_samplerate"])
                    while not blocks.empty():
                        latest = np.concatenate([latest, blocks.get_nowait()])[-int(LISTEN_SECONDS * rate):]
                    now = time.monotonic()
                    found = read(latest, rate, TUNINGS[at], only) if len(latest) >= int(LISTEN_SECONDS * rate) else None
                    if found:
                        reading, read_at = found, now
                    elif now - read_at > _KEEP_SECONDS:
                        reading = None
                    live.update(render(now), refresh=True)
            except KeyboardInterrupt:
                pass
    finally:
        if stream:
            stream.close()
