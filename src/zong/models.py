"""The models Zong runs on your Mac. `zong init` downloads them once; after that
recognition works offline (apart from the Genius lookup)."""

import threading

from zong import isolate, transcribe

WHISPER, DEMUCS, RMVPE = "Whisper (lyrics)", "Demucs (voice isolation)", "RMVPE (pitch)"
SIZES = {WHISPER: 1_614_000_000, DEMUCS: 84_000_000, RMVPE: 181_000_000}  # to download, in bytes

using = threading.Lock()  # held while they work: a take being filed and another being rated take turns on the GPU


class NotDownloaded(Exception):
    """Models that are needed aren't downloaded yet: `names`."""

    def __init__(self, names: list[str]):
        super().__init__(f"{', '.join(names)} {'is' if len(names) == 1 else 'are'}n't downloaded yet.")
        self.names = names


def ready(model: str) -> None:
    """Has it ready to work, which takes a few seconds the first time."""
    from zong import rmvpe  # see missing()

    if model == RMVPE:
        rmvpe.model(rmvpe.usual_device())
    else:
        {WHISPER: transcribe.model, DEMUCS: isolate.separator}[model]()


def is_ready(model: str) -> bool:
    from zong import rmvpe

    return {WHISPER: transcribe.model, DEMUCS: isolate.separator, RMVPE: rmvpe.model}[model].cache_info().currsize > 0


def check() -> None:
    """Raises NotDownloaded if any model is missing()."""
    if names := missing():
        raise NotDownloaded(names)


def missing() -> list[str]:
    """Models that aren't fully downloaded yet (e.g. after an interrupted `zong init`). Checked without going online."""
    from huggingface_hub import snapshot_download

    from zong import rmvpe  # imports torch, which takes half a second: only when a command needs the models

    absent = []
    try:  # Whisper comes as a whole repo, whose cached file list says whether the snapshot is complete
        snapshot_download(transcribe.MODEL, local_files_only=True)
    except Exception:
        absent.append(WHISPER)
    if not _demucs_cached():
        absent.append(DEMUCS)
    if not _cached(rmvpe.HF_REPO, rmvpe.WEIGHTS):  # one file from a larger repo
        absent.append(RMVPE)
    return absent


def _cached(repo: str, file: str) -> bool:
    from huggingface_hub import try_to_load_from_cache

    return isinstance(try_to_load_from_cache(repo, file), str)


def _demucs_cached() -> bool:
    """Demucs's bag file and every model it lists. They're fetched one by one, leaving no file list
    to check, and a missing one would make Demucs quietly download a copy from elsewhere."""
    import yaml  # comes with Demucs
    from huggingface_hub import try_to_load_from_cache

    bag = try_to_load_from_cache(isolate.HF_REPO, f"{isolate.MODEL}.yaml")
    if not isinstance(bag, str):
        return False
    with open(bag) as f:
        signatures = (yaml.safe_load(f) or {}).get("models") or []
    return bool(signatures) and all(_cached(isolate.HF_REPO, f"{sig}.safetensors") for sig in signatures)


def download() -> None:
    from demucs.hf import get_hf_model
    from huggingface_hub import hf_hub_download, snapshot_download

    from zong import rmvpe

    snapshot_download(transcribe.MODEL)
    get_hf_model(isolate.MODEL)  # from HF_REPO, and no fallback: a failed download should say so
    hf_hub_download(rmvpe.HF_REPO, rmvpe.WEIGHTS)


def downloaded_bytes() -> int:
    """How much room the models' cache takes: how far a download() going on elsewhere has got."""
    import os

    from huggingface_hub import constants

    total = 0
    for folder, _, files in os.walk(constants.HF_HUB_CACHE):
        for name in files:
            try:
                total += os.lstat(os.path.join(folder, name)).st_blocks * 512
            except FileNotFoundError:
                pass  # a part, just put in its place
    return total


if __name__ == "__main__":  # for the desktop app, whose own process is offline (see desktop.py)
    download()
