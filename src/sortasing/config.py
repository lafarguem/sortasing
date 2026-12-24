"""Settings chosen with `sorta init`, kept in ~/.config/sortasing/config.toml.

Command-line flags and environment variables override them.
"""

import json
import os
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

from sortasing import rating

PATH = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "sortasing" / "config.toml"
DEFAULT_LIBRARY = "~/Music/Sortasing"
FORMER_LIBRARY = "~/Music/Woodshed"  # the default when this was called Woodshed


# Earlier versions saved every setting, rating reference points included, so a saved default doesn't mean
# it was chosen: a value that was the default then gives way to today's (as long as that stays consistent).
_FORMER_DEFAULTS = {"pitch_best_cents": 5.0, "pitch_worst_cents": 25.0}
REFERENCES = ("pitch_best_cents", "pitch_worst_cents", "timing_best_percent", "timing_worst_percent",
               "pitch_weight_percent", "melody_best_cents", "melody_worst_cents")


class Unreadable(SystemExit):
    """config.toml isn't valid TOML. Every command stops with this message, except `sorta init`, which starts over."""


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
    # Pitch against a song's reference melody (`sorta reference`), instead of its scale: the same, in cents off it.
    melody_best_cents: float = rating.DEFAULTS.melody_cents[0]
    melody_worst_cents: float = rating.DEFAULTS.melody_cents[1]

    def references(self) -> rating.References:
        if not self.consistent():
            raise SystemExit(f"The rating settings in {PATH} are inconsistent (each 10/10 value must be below its "
                             "0/10 value, and pitch's share between 0 and 100%). Run `sorta init` to set them again.")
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
    """The settings from when this was called Woodshed, the first time (with the phone's key, so its link still works)."""
    before = PATH.parent.with_name("woodshed")
    if not PATH.parent.exists() and before.is_dir():
        before.rename(PATH.parent)


def _library() -> str:
    """Where recordings go if no settings say: still the former default, if that's where they are."""
    former = Path(FORMER_LIBRARY).expanduser().is_dir() and not Path(DEFAULT_LIBRARY).expanduser().exists()
    return FORMER_LIBRARY if former else DEFAULT_LIBRARY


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
        raise Unreadable(f"Can't read {PATH}: {e}. Fix it or run `sorta init` again.") from None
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
