"""What the Mac's Python gives for sounds made here, for tests/as_on_the_mac.rs to compare with:
uv run android/core/tests/expected.py"""

import json
from pathlib import Path

import numpy as np
import torch
from zong import along, rmvpe, tuner

RATE = 48_000
rng = np.random.default_rng(1)
t = np.arange(int(0.52 * RATE)) / RATE
voice = sum(np.sin(2 * np.pi * 220 * n * t + 0.3 * np.sin(2 * np.pi * 5.5 * t)) / n for n in range(1, 9)) * 0.05
voice = (voice + rng.normal(0, 0.002, len(t))).astype(np.float32)

given = {}


def model(mel):
    """Stands in for the tracker: keeps what it's given, and answers with something to read."""
    given["mel"] = mel[0].numpy()
    bins = torch.arange(360)[None, None]
    at = 120 + 40 * torch.sin(torch.arange(mel.shape[-1]) / 5)
    return 0.9 * torch.exp(-((bins - at[None, :, None]) / 2.5) ** 2)


basis = rmvpe._model("cpu")[1]
rmvpe._model = lambda device: (model, basis)
live = along.Live(RATE, "cpu")
read = live.feed(voice)
salience = model(torch.from_numpy(given["mel"])[None])[0].numpy()

LOW = 16_000  # enough for strings, and shorter to write down
seconds = np.arange(int(0.4 * LOW)) / LOW
strings = []
for hz in (82.0, 110.7, 146.0, 196.5, 247.5, 329.0):
    plucked = sum(np.sin(2 * np.pi * hz * n * seconds) / n**1.3 for n in range(1, 10)) * np.exp(-2 * seconds) * 0.2
    plucked = (plucked + rng.normal(0, 0.003, len(seconds))).astype(np.float32)
    strings.append({"sound": plucked.tolist(), "heard": tuner.state(tuner.TUNINGS[0], tuner.heard(plucked, LOW))})

short = lambda values: [float(f"{x:.4g}") for x in np.ravel(values)]  # noqa: E731
Path(__file__).with_name("expected.json").write_text(json.dumps({
    "voice": short(voice), "mel": short(given["mel"]), "salience": short(salience), "read": read,
    "strings": [{"sound": short(s["sound"]), "string": s["heard"]["string"], "cents": s["heard"]["cents"]} for s in strings]}))
