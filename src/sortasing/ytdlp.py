"""The desktop app's own yt-dlp, with the Deno it runs YouTube's scripts in: installed the first time something is
asked of YouTube, by the uv the app ships, in a folder of its own. YouTube keeps changing, so it's updated once a week
when used, and when YouTube turns it away (youtube.Refused)."""

import json
import shutil
import sys
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

from sortasing import youtube
from sortasing.listener import Listener

PACKAGE = "yt-dlp[default,pin-deno]"
LATEST = "https://pypi.org/pypi/yt-dlp/json"
CHECK_EVERY = 7 * 24 * 3600  # seconds


class YtDlp:
    def __init__(self, folder: Path, uv: Path):
        self.folder, self._uv = folder, uv
        self._python = folder / "bin/python"
        youtube.program = youtube.Program([str(self._python), "-m", "yt_dlp", "--ignore-config"],
                                          "yt-dlp is not installed", "Sortasing updates it every week",
                                          folder / "bin")

    def installed(self) -> str | None:
        """Its version. None too if the Python it was installed with is gone, after an update of the app."""
        if not self._python.exists():
            return None
        return next((found.name.removeprefix("yt_dlp-").removesuffix(".dist-info")
                     for found in self.folder.glob("lib/python*/site-packages/yt_dlp-*.dist-info")), None)

    def ready(self, listener: Listener) -> None:
        """To be called before youtube.py is used. Raises youtube.YouTubeError if it can't be installed."""
        if self.installed() is None:
            with listener.step("Installing yt-dlp, to get recordings from YouTube (only needed once)…"):
                self._install()
        elif time.time() - self._checked.stat().st_mtime > CHECK_EVERY if self._checked.exists() else True:
            try:
                self.update(listener)
            except youtube.YouTubeError:
                pass  # the one there may still do

    def update(self, listener: Listener) -> bool:
        """Whether there was a newer one. The one there stays as it is until the new one is ready."""
        try:
            request = urllib.request.Request(LATEST, headers={"User-Agent": "sortasing"})
            with urllib.request.urlopen(request, timeout=10) as response:
                latest = json.load(response)["info"]["version"]
        except (OSError, ValueError, KeyError) as e:
            raise youtube.YouTubeError(f"couldn't look for a newer yt-dlp ({e})") from None
        if newer := latest != self.installed():
            with listener.step("Updating yt-dlp…"):
                self._install()
        self._checked.touch()
        return newer

    @property
    def _checked(self) -> Path:
        return self.folder / "checked"

    def _install(self) -> None:
        new, old = (self.folder.with_name(f"{self.folder.name}.{name}") for name in ("new", "old"))
        for left in (new, old):
            shutil.rmtree(left, ignore_errors=True)
        self.folder.parent.mkdir(parents=True, exist_ok=True)
        self._run("venv", "--relocatable", "--python", sys.executable, str(new))
        self._run("pip", "install", "--only-binary", ":all:", "--python", str(new / "bin/python"), PACKAGE)
        if self.folder.exists():
            self.folder.rename(old)
        new.rename(self.folder)
        self._checked.touch()
        shutil.rmtree(old, ignore_errors=True)

    def _run(self, *args: str) -> None:
        try:
            done = youtube.run([str(self._uv), "--no-cache", "--no-config", *args])
        except OSError as e:
            raise youtube.YouTubeError(f"couldn't install yt-dlp: {e}") from None
        if done.returncode:
            said = " ".join(done.stderr.split())
            raise youtube.YouTubeError(f"couldn't install yt-dlp: {said[-300:] or 'it stopped'}")


def getting(program: YtDlp | None, listener: Listener, get: Callable):
    """What `get` gets from YouTube, with the app's yt-dlp ready; updated, if YouTube turns it away. With no
    `program`, the yt-dlp on the PATH is used as it is."""
    if program:
        program.ready(listener)
    try:
        return get()
    except youtube.Refused:
        if not program or not program.update(listener):
            raise
    return get()
