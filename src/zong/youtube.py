"""Finding a song's original recording on YouTube, through yt-dlp if you've installed it (brew install yt-dlp).

It's only used when you ask (`zong original`), and only downloads the video you pick. The download is
deleted once its melody has been followed: what's kept, in the song's folder, is the melody and the recording as
two mp3s to sing along to, its singer and the rest (library.set_original()). yt-dlp is left to
you, not bundled, because YouTube keeps changing and yt-dlp needs updating every few weeks to keep up. (The desktop
app installs its own, and updates it: ytdlp.py.)

YouTube sometimes turns away a video's audio (HTTP 403) that it serves a moment later: the addresses yt-dlp is
given for it can be refused, and asking again gets new ones. So a download refused that way, or cut off, is tried
again (_PAUSES); an older yt-dlp is refused far more often, and is told to be updated.
"""

import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path


class YouTubeError(Exception):
    pass


class Refused(YouTubeError):
    """YouTube turned yt-dlp away, however many times it was tried: a newer one may do."""


@dataclass
class Program:
    """The yt-dlp to run."""
    command: list[str] = field(default_factory=lambda: ["yt-dlp"])
    missing: str = "yt-dlp is not installed (brew install yt-dlp)"
    old: str = "brew upgrade yt-dlp"
    beside: Path | None = None  # where the programs it runs are, if not on the PATH


program = Program()
_running: set[subprocess.Popen] = set()


def run(command: list[str], env: dict | None = None) -> subprocess.CompletedProcess:
    """Runs it to the end, or until stop()."""
    with subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, errors="replace") as child:
        _running.add(child)
        try:
            out, err = child.communicate()
        except BaseException:  # Ctrl+C
            child.kill()
            raise
        finally:
            _running.discard(child)
    return subprocess.CompletedProcess(command, child.returncode, out, err)


def stop() -> None:
    """Stops what's being got."""
    for child in list(_running):
        child.kill()


@dataclass
class Video:
    url: str
    title: str
    channel: str
    seconds: float | None  # None when YouTube doesn't say (a live stream, say)
    description: str = ""  # its start, as YouTube's search results show it


def available() -> bool:
    return shutil.which(program.command[0]) is not None


def _run(args: list[str]) -> str:
    try:
        path = os.environ.get("PATH", "")
        done = run([*program.command, "--no-warnings", *args],
                   {**os.environ, "PATH": f"{program.beside}:{path}" if program.beside else path})
    except FileNotFoundError:
        raise YouTubeError(program.missing) from None
    if done.returncode:
        lines = done.stderr.strip().splitlines()
        raise YouTubeError(lines[-1].removeprefix("ERROR: ") if lines else f"yt-dlp failed ({done.returncode})")
    return done.stdout


def search(query: str, results: int = 5) -> list[Video]:
    """YouTube's first videos for `query`."""
    videos = []
    for line in _run(["--flat-playlist", "--dump-json", f"ytsearch{results}:{query}"]).splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if url := entry.get("webpage_url") or entry.get("url"):
            videos.append(Video(url, entry.get("title") or url, entry.get("channel") or entry.get("uploader") or "",
                                entry.get("duration"), " ".join((entry.get("description") or "").split())))
    return videos


_PAUSES = (3.0, 10.0)  # seconds before each download tried again
_PASSING = re.compile(r"HTTP Error (403|429|5\d\d)|timed out|Connection (reset|aborted)|IncompleteRead|Read timed",
                      re.I)  # what going again can get past (not a video gone or private)


def download(url: str, folder: Path) -> tuple[Path, str]:
    """The video's audio, saved into `folder` (as it is on YouTube: no re-encoding), and the video's title."""
    title = ""
    for pause in (*_PAUSES, None):
        for left in folder.glob("original.*"):  # a part of the last try
            left.unlink()
        try:
            title = _run(["--no-playlist", "--no-simulate", "--print", "title", "--no-progress",
                          "-f", "bestaudio[ext=m4a]/bestaudio", "-o", str(folder / "original.%(ext)s"), url]).strip()
            break
        except YouTubeError as e:
            if not _PASSING.search(str(e)):
                raise
            if pause is None:
                refused = "403" in str(e)
                hint = f" (an older yt-dlp is often turned away: {program.old})" if refused else ""
                raise (Refused if refused else YouTubeError)(f"{e}, {len(_PAUSES) + 1} times{hint}") from None
            time.sleep(pause)
    saved = [p for p in folder.glob("original.*") if p.suffix != ".part"]
    if not saved:
        raise YouTubeError("yt-dlp didn't save the audio")
    return saved[0], title or url
