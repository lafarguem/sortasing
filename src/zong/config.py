"""Settings chosen with `zong init`, kept in ~/.config/zong/config.toml.

Command-line flags and environment variables override them.
"""

import json
import os
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

from zong import rating

PATH = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "zong" / "config.toml"
DEFAULT_LIBRARY = "~/Music/Zong"
FORMER_LIBRARIES = ("~/Music/Sortasing", "~/Music/Woodshed")  # the defaults when this was called that, latest first


# Earlier versions saved every setting, rating reference points included, so a saved default doesn't mean
# it was chosen: a value that was the default then gives way to today's (as long as that stays consistent).
_FORMER_DEFAULTS = {"pitch_best_cents": 5.0, "pitch_worst_cents": 25.0}
REFERENCES = ("pitch_best_cents", "pitch_worst_cents", "timing_best_percent", "timing_worst_percent",
               "pitch_weight_percent", "melody_best_cents", "melody_worst_cents")


SHARED = ("genius_token", *REFERENCES)  # what the phone app has too, kept the same as here


class Unreadable(SystemExit):
    """config.toml isn't valid TOML. Every command stops with this message, except `zong init`, which starts over."""


@dataclass
class Config:
    library: str = DEFAULT_LIBRARY
    device: str | None = None  # input device name; None is the system default
    genius_token: str | None = None
    # Rating reference points: the value that scores 10, and the one that scores 0.
    pitch_best_cents: float = rating.DEFAULTS.pitch_cents[0]
    pitch_worst_cents: float = rating.DEFAULTS.pitch_cents[1]
    timing_best_percent: float = 100 * rating.DEFAULTS.tempo_spread[0]
    timing_worst_percent: float = 100 * rating.DEFAULTS.tempo_spread[1]
    phone: bool = False  # whether the desktop app puts up the page to record from your phone
    take_format: str = "mp3"  # or "m4a": Apple Lossless, about 4 times larger
    pitch_weight_percent: float = 100 * rating.DEFAULTS.pitch_weight  # of the overall rating; timing is the rest
    # Pitch against a song's reference melody (`zong reference`), instead of its scale: the same, in cents off it.
    melody_best_cents: float = rating.DEFAULTS.melody_cents[0]
    melody_worst_cents: float = rating.DEFAULTS.melody_cents[1]

    def references(self) -> rating.References:
        if not self.consistent():
            raise SystemExit(f"The rating settings in {PATH} are inconsistent (each 10/10 value must be below its "
                             "0/10 value, and pitch's share between 0 and 100%). Run `zong init` to set them again.")
        return rating.References((float(self.pitch_best_cents), float(self.pitch_worst_cents)),
                                 (float(self.timing_best_percent) / 100, float(self.timing_worst_percent) / 100),
                                 (float(self.melody_best_cents), float(self.melody_worst_cents)),
                                 float(self.pitch_weight_percent) / 100)

    def consistent(self) -> bool:
        return (0 <= float(self.pitch_best_cents) < float(self.pitch_worst_cents)
                and 0 <= float(self.timing_best_percent) < float(self.timing_worst_percent)
                and 0 <= float(self.melody_best_cents) < float(self.melody_worst_cents)
                and 0 <= float(self.pitch_weight_percent) <= 100)


def _bring() -> None:
    """The settings from when this was called Sortasing, or Woodshed, the first time (with the phone's key, so its link
    still works)."""
    for name in ("sortasing", "woodshed"):
        if not PATH.parent.exists() and (before := PATH.parent.with_name(name)).is_dir():
            before.rename(PATH.parent)


def _library() -> str:
    """Where recordings go if no settings say: still the former default, if that's where they are."""
    return next((folder for folder in (DEFAULT_LIBRARY, *FORMER_LIBRARIES) if Path(folder).expanduser().is_dir()),
                DEFAULT_LIBRARY)


def exists() -> bool:
    _bring()
    return PATH.exists()


def load() -> Config:
    _bring()
    try:
        data = tomllib.loads(PATH.read_text())
    except FileNotFoundError:
        return Config(library=_library())
    except tomllib.TOMLDecodeError as e:
        raise Unreadable(f"Can't read {PATH}: {e}. Fix it or run `zong init` again.") from None
    data.setdefault("library", _library())
    known = {f.name for f in fields(Config)}
    saved = Config(**{key: value for key, value in data.items() if key in known})
    today = Config(**{key: value for key, value in data.items() if key in known and _FORMER_DEFAULTS.get(key) != value})
    return today if today.consistent() else saved


def save(config: Config) -> None:
    _bring()
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.touch(mode=0o600, exist_ok=True)
    PATH.chmod(0o600)  # it holds your Genius token
    defaults = Config()
    # Reference points left at their defaults aren't saved, so that better defaults reach you.
    values = {f.name: getattr(config, f.name) for f in fields(Config)
              if not (f.name in (*REFERENCES, "phone") and getattr(config, f.name) == getattr(defaults, f.name))}
    # A JSON string is also a valid TOML string, as long as characters like 🎸 are written as they are:
    # JSON would escape them as surrogate pairs (\ud83c\udfb8), which TOML refuses.
    PATH.write_text("".join(f"{key} = {json.dumps(value, ensure_ascii=False)}\n"
                            for key, value in values.items() if value is not None))


def change(settings: Config, given: dict) -> None:
    """Changes some of the SHARED settings, as the phone app asks, and saves them. ValueError if they make no sense."""
    saved = load()
    for name, value in given.items():
        right = value is None or isinstance(value, str) if name == "genius_token" else (
            isinstance(value, int | float) and not isinstance(value, bool))
        if name not in SHARED or not right:
            raise ValueError(name)
        setattr(saved, name, value)
    if not saved.consistent():
        raise ValueError("inconsistent")
    save(saved)
    for name in given:
        setattr(settings, name, getattr(saved, name))
