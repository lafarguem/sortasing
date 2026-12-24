"""The desktop app's own yt-dlp (ytdlp.py), installed by a stand-in for uv."""

import io
import json
import os
import time

import pytest

from sortasing import youtube, ytdlp
from sortasing.listener import Listener

UV = """#!/bin/sh
echo "$@" >> "{log}"
[ -e "{broken}" ] && echo "no network" >&2 && exit 1
case "$3" in
venv) for last; do :; done; mkdir -p "$last/bin"; touch "$last/bin/python";;
pip) mkdir -p "$(dirname "$(dirname "$8")")/lib/python3.14/site-packages/yt_dlp-$(cat "{version}").dist-info";;
esac
"""


@pytest.fixture
def program(tmp_path, monkeypatch):
    monkeypatch.setattr(youtube, "program", youtube.program)  # put back afterwards
    log, version, uv = tmp_path / "log", tmp_path / "version", tmp_path / "uv"
    version.write_text("2026.12.1")
    uv.write_text(UV.format(log=log, version=version, broken=tmp_path / "broken"))
    uv.chmod(0o755)
    monkeypatch.setattr(ytdlp.urllib.request, "urlopen", lambda *args, **how: io.BytesIO(
        json.dumps({"info": {"version": version.read_text()}}).encode()))
    made = ytdlp.YtDlp(tmp_path / "Application Support" / "yt-dlp", uv)
    made.version, made.log, made.broken = version, log, tmp_path / "broken"
    return made


def test_its_installed_once_then_updated_every_week(program):
    program.ready(Listener())
    assert program.installed() == "2026.12.1" and youtube.program.command[0] == str(program.folder / "bin/python")
    program.version.write_text("2026.12.8")
    program.ready(Listener())
    assert program.installed() == "2026.12.1"  # not a week yet
    old = time.time() - ytdlp.CHECK_EVERY - 10
    os.utime(program.folder / "checked", (old, old))
    program.ready(Listener())
    assert program.installed() == "2026.12.8"
    assert sorted(p.name for p in program.folder.parent.iterdir()) == ["yt-dlp"]


def test_the_one_there_stays_if_it_cant_be_updated(program):
    program.ready(Listener())
    program.version.write_text("2026.12.8")
    program.broken.touch()
    os.utime(program.folder / "checked", (0, 0))
    program.ready(Listener())
    assert program.installed() == "2026.12.1"


def test_it_says_why_it_cant_be_installed(program):
    program.broken.touch()
    with pytest.raises(youtube.YouTubeError, match="couldn't install yt-dlp: no network"):
        program.ready(Listener())


def test_its_updated_when_youtube_turns_it_away(program):
    program.ready(Listener())
    tried = []

    def get():
        tried.append(program.installed())
        if tried[-1] != "2026.12.8":
            raise youtube.Refused("HTTP Error 403")
        return "got"

    with pytest.raises(youtube.Refused):  # there's no newer one
        ytdlp.getting(program, Listener(), get)
    program.version.write_text("2026.12.8")
    assert ytdlp.getting(program, Listener(), get) == "got" and tried == ["2026.12.1", "2026.12.1", "2026.12.8"]
