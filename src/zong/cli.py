"""zong: record a cover, and Zong files it under the song's name."""

import os
import re
import shlex
import sys
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal, NoReturn

import mutagen
import numpy as np
import typer
from rich.console import Console
from rich.markup import escape
from rich.prompt import Confirm, FloatPrompt, IntPrompt, Prompt
from rich.table import Table
from rich.text import Text

from zong import (
    audio,
    config,
    feedback,
    filing,
    genius,
    library as lib,
    melody,
    microphones,
    models,
    originals,
    phone,
    rating,
    tuner,
    widgets,
    youtube,
    zong_core,
)
from zong.feedback import Rated
from zong.filing import Choice, Filed, Heard
from zong.library import Library, Take
from zong.listener import Listener

if TYPE_CHECKING:
    from zong import isolate

# Recognition runs offline; `zong init` downloads the models it needs.
os.environ.setdefault("HF_HUB_OFFLINE", "1")

app = typer.Typer(help="Record your covers; Zong recognizes the song and files each take by date.",
                  no_args_is_help=True, add_completion=False)
console = Console()


class Terminal(Listener):
    """Shows in the terminal what the core tells."""

    def step(self, doing: str):
        return console.status(escape(doing))

    def heard(self, lines: list[str]) -> None:
        if lines:
            heard = " / ".join(lines)
            console.print(f"[dim]Heard: “{escape(heard[:90])}{'…' if len(heard) > 90 else ''}”[/dim]")
        else:
            console.print("[dim]Didn't hear any lyrics.[/dim]")

    def recognized(self, song: str, artist: str | None) -> None:
        console.print(f"Recognized [bold]{escape(song)}[/bold] "
                      + (f"by {escape(artist)} on Genius." if artist is not None else "from your earlier takes."))

    def no_genius_token(self) -> None:
        console.print("[dim]Add a Genius token with `zong init` to recognize songs you haven't recorded before.[/dim]")

    def genius_failed(self, why: str) -> None:
        console.print(f"[yellow]{escape(why)}[/yellow]")

    def filed(self, filed: Filed) -> None:
        console.print(f"[green]✓[/green] Saved [bold]{escape(str(filed.path.relative_to(filed.root)))}[/bold]"
                      + (f" (take {filed.number} of {filed.count})" if filed.number else ""))
        if filed.count == 1 and not filed.has_original:
            how = "it can find the original on YouTube" if youtube.available() else "give it a recording of the original"
            console.print(f"[dim]To rate your pitch against the original's melody: zong original "
                          f"{escape(shlex.quote(filed.song))} ({how}).[/dim]")
        if filed.rated:
            _take_report(filed.rated, filed.earlier, config.load().marks(), filed.original)

    def outdated_original(self, song: str, original: lib.Original) -> None:
        console.print(f"[yellow]The original of “{escape(song)}” was analyzed by an older version of "
                      f"Zong, so it's rated against its scale. Set it again: zong original "
                      f"{escape(shlex.quote(song))} {escape(shlex.quote(original.file))}[/yellow]")  # a file or a link

    def filing_sent(self, recorded: datetime) -> None:
        console.rule(f"Take from your phone, recorded {recorded:%Y-%m-%d %H:%M}")

    def asking(self) -> None:
        console.print("[dim]Not sure which song this is: asking your phone.[/dim]")

    def filing_failed(self, why: str) -> None:
        console.print(f"[red]Couldn't file the take from your phone: {escape(why)}[/red] It waits to be filed.")

    def original_kept(self, song: str, shown: str, lines: int, older: int) -> None:
        console.print(f"[green]✓[/green] “{escape(song)}” is now rated against the melody of "
                      f"{escape(shown)} ({lines} lines heard).")
        if older:
            console.print(f"{older} of its takes {'was' if older == 1 else 'were'} filed before Zong kept their "
                          "melody: `zong progress` analyzes them the first time (it takes a while).")

    def lyrics_failed(self, song: str, why: str) -> None:
        console.print(f"[dim]{escape(why)}: singing along to “{escape(song)}” shows the words heard in the "
                      "recording.[/dim]")

    def lyrics_timed(self, song: str, lines: int, written: bool) -> None:
        if lines:
            console.print(f"[green]✓[/green] Singing along to “{escape(song)}” shows its lyrics from Genius "
                          f"({lines} lines).")
        else:
            console.print(f"[dim]The lyrics Genius has for “{escape(song)}” {'aren’t' if written else 'are none of'} "
                          "what's sung in the recording: singing along shows the words heard in it.[/dim]")

    def tab_found(self, shown: str) -> None:
        console.print(f"Got {escape(shown)}.")

    def tab_words(self, song: str, words: int) -> None:
        console.print(f"[green]✓[/green] The lyrics of “{escape(song)}” go by the words under the notes of "
                      f"its tab ({words} words).")

    def tab_words_failed(self, song: str, why: str) -> None:
        console.print(f"[dim]Couldn't get the tab of “{escape(song)}” again ({escape(why)}): "
                      "it stays as it was.[/dim]")


terminal = Terminal()

MELODY_LIMIT = 200  # the most cents off the original's melody that 0/10 can be set to
GENIUS_CLIENTS_URL = "https://genius.com/api-clients"

LibraryOpt = Annotated[Path | None, typer.Option("--library", "-l", envvar="ZONG_DIR", show_default=False,
                                                 help="Folder holding your songs. [default: set by `zong init`]")]
LanguageOpt = Annotated[str | None, typer.Option(envvar="ZONG_LANGUAGE",
                                                 help="Language you sing in (en, fr…). Detected if omitted.")]
TakeOpt = Annotated[int | None, typer.Option("--take", "-t", min=1, show_default=False,
                                             help="Just this take, numbered as `zong progress` numbers them.")]
IsolateOpt = Annotated[bool, typer.Option(help="Separate your voice from the instrument: needed to rate the take, "
                                               "and far better lyrics when the instrument is loud.")]


@app.command()
def init():
    """Choose where recordings go, your microphone, your Genius token, and how strict ratings are."""
    os.environ["HF_HUB_OFFLINE"] = "0"  # this is where the models get downloaded
    try:
        settings = config.load()
    except config.Unreadable:  # start over, rather than leave no way to fix it but a text editor
        console.print(f"[yellow]Can't read {escape(lib.tilde(config.PATH))}, so starting from the defaults.[/yellow]\n")
        settings = config.Config()
    console.print("[bold]Let's set up Zong.[/bold] Press Enter to keep the value in brackets.\n")

    console.print("[bold]1. Where should your recordings go?[/bold]")
    before = Path(settings.library).expanduser()
    folder = Path(Prompt.ask("Folder", default=settings.library)).expanduser()
    _offer_move(before, folder)
    folder.mkdir(parents=True, exist_ok=True)
    settings.library = lib.tilde(folder)
    settings.take_format = _pick_format(settings.take_format)

    console.print("\n[bold]2. Which microphone do you record with?[/bold]")
    settings.device = _pick_device(settings.device)

    console.print("\n[bold]3. Genius access token[/bold] (optional)")
    console.print(f"It lets Zong recognize songs you haven't recorded yet. Create a free API client at "
                  f"{GENIUS_CLIENTS_URL}, then click “Generate Access Token”.")
    settings.genius_token = _ask_token(settings.genius_token)

    console.print("\n[bold]4. How should takes be rated?[/bold]")
    console.print(f"  Pitch:  10/10 at {settings.pitch_best_cents:g}¢ off or closer, 0/10 at {settings.pitch_worst_cents:g}¢ "
                  "(100¢ = a semitone; notes picked at random land around 38¢)")
    console.print(f"          against its original (zong original): 10/10 at {settings.melody_best_cents:g}¢ "
                  f"off or closer, 0/10 at {settings.melody_worst_cents:g}¢")
    console.print(f"  Timing: 10/10 at ±{settings.timing_best_percent:g}% tempo wobble or steadier, "
                  f"0/10 at ±{settings.timing_worst_percent:g}%")
    console.print(f"  Rating: {_shares(settings.pitch_weight_percent)}")
    console.print("[dim]Changing these re-scores all your takes instantly.[/dim]")
    if _interactive():
        if widgets.pick(console, ["Keep them", "Adjust them"]) == 1:
            _slide_marks(settings)
    elif Confirm.ask("Change them?", default=False):
        settings.pitch_best_cents, settings.pitch_worst_cents = _ask_range(
            "Pitch, in cents off the true note", settings.pitch_best_cents, settings.pitch_worst_cents, limit=50)
        settings.melody_best_cents, settings.melody_worst_cents = _ask_range(
            "Pitch against the original's melody, in cents off it", settings.melody_best_cents,
            settings.melody_worst_cents, limit=MELODY_LIMIT)
        settings.timing_best_percent, settings.timing_worst_percent = _ask_range(
            "Timing, in ± % tempo wobble", settings.timing_best_percent, settings.timing_worst_percent, limit=15)
        settings.pitch_weight_percent = _ask_share(settings.pitch_weight_percent)

    config.save(settings)
    console.print(f"\n[green]✓[/green] Saved to {escape(lib.tilde(config.PATH))}")

    if missing := models.missing():
        console.print(f"Downloading {', '.join(missing)} (about 1.9 GB, only once)…")
        models.download()
    console.print("[green]✓[/green] Ready. Run [bold]zong rec[/bold] and play.")


@app.command()
def rec(
    library: LibraryOpt = None,
    language: LanguageOpt = None,
    auto_stop: Annotated[float | None, typer.Option(help="Stop after this many seconds of silence.")] = None,
    device: Annotated[str | None, typer.Option(envvar="ZONG_DEVICE", show_default=False,
                                               help="Input device number or name (see `zong devices`).")] = None,
    channels: Annotated[int, typer.Option(help="Input channels to record (2 for a stereo interface).")] = 1,
    isolate: IsolateOpt = True,
    later: Annotated[bool, typer.Option("--later", help="Only record: the take waits to be filed by `zong add`, "
                                                        "so you can record the next one right away.")] = False,
    lossless: Annotated[bool | None, typer.Option("--m4a/--mp3", show_default=False,
                                                  help="Save this take as Apple Lossless (.m4a) or as MP3, instead "
                                                       "of as `zong init` chose.")] = None,
):
    """Record a take, recognize the song, and file it."""
    import sounddevice as sd

    from zong.recorder import MicrophoneLost, record

    settings = _settings()
    take_format = settings.take_format if lossless is None else "m4a" if lossless else "mp3"
    songs = Library(library or Path(settings.library), take_format)
    device = device or settings.device
    started = datetime.now()
    raw = songs.raw_path(started, "" if lossless is None else f".{take_format}")  # the format, for whenever it's filed
    recording = raw.with_suffix(".recording")  # not waiting to be filed until it's finished
    try:
        record(recording, console, int(device) if device and device.isdigit() else device, channels, auto_stop)
    except MicrophoneLost:
        console.print(f"[red]“{escape(device or 'Your default microphone')}” stopped sending sound, so the recording ended "
                      "there.[/red] What came before is kept.")
    except (ValueError, sd.PortAudioError) as e:  # no such device, or it can't record that way (e.g. --channels)
        console.print(f"[red]Can't record from “{escape(device or 'your default microphone')}”: {escape(str(e))}."
                      "[/red] Plug it in, or pick another microphone with `zong init` or --device.")
        raise typer.Exit(1) from None
    finally:
        if recording.exists():
            recording.rename(raw)
    if later:
        samples = audio.load(raw)
        if not _worth_keeping(samples, *audio.playing_bounds(samples)):
            raw.unlink()
            return
        waiting = len(songs.waiting())
        console.print(f"[green]✓[/green] Kept for later ({waiting} take{'' if waiting == 1 else 's'} waiting). "
                      f"File {'it' if waiting == 1 else 'them'} with [bold]zong add[/bold].")
        return
    try:
        _file_take(raw, started, songs, language, isolate, settings.genius_token, from_mic=True)
    except BaseException:
        console.print(f"[yellow]Your recording is safe in {escape(str(raw))}; run `zong add` to file it.[/yellow]")
        raise
    raw.unlink()


@app.command()
def add(
    paths: Annotated[list[Path] | None, typer.Argument(
        exists=True, show_default=False,
        help="Audio files (any format), or folders to pick the songs out of. None: the takes waiting to be filed "
             "(from `zong rec --later`).")] = None,
    library: LibraryOpt = None,
    language: LanguageOpt = None,
    isolate: IsolateOpt = True,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Only show which recordings would be filed.")] = False,
):
    """File recordings you already have, e.g. voice memos, or the takes you recorded to file later. Give it a
    folder and it picks out the songs.

    The originals are left untouched, and a recording already filed is never filed twice.
    """
    settings = _settings()
    songs = Library(library or Path(settings.library), settings.take_format)
    lock = None if paths else filing.recover(songs)  # noqa: F841 (held until this stops)
    recordings = filing.recordings(paths, songs) if paths else filing.waiting(songs)
    if not recordings and not paths:
        console.print("No takes are waiting to be filed. To file recordings you have: zong add ~/Downloads/memo.m4a")
        return
    filed, passed_over = songs.sources(), songs.skipped()
    waiting = {p.resolve() for p in songs.waiting()}  # Zong's own raw copies: `zong rec --later`, or one that failed
    tally: Counter[str] = Counter()
    unsure: list[tuple[Heard, str, list[genius.Candidate], str]] = []  # from folders or waiting: asked at the end
    listened: list[Heard] = []  # encoded for filing: see _listen()

    def filed_as(heard: Heard, choice: Choice, source: str) -> None:
        filed[source] = filing.save(heard, choice, songs, terminal, source, songs.noted(heard.src)).path
        tally["filed"] += 1
        if heard.src in waiting:  # filed at last: the raw copy has done its job
            songs.forget(heard.src)

    try:
        for path, recorded, kind in recordings:
            source = lib.fingerprint(path)
            if source in filed:
                if kind == "named":
                    console.print(f"{escape(path.name)} is already filed, as "
                                  f"{escape(str(filed[source].relative_to(songs.root)))}.")
                if path in waiting and not dry_run:
                    songs.forget(path)
                tally["already filed"] += 1
                continue
            if kind == "folder" and source in passed_over:
                tally[passed_over[source]] += 1
                continue
            console.rule(escape(path.name) if kind != "waiting" else f"Take recorded {recorded:%Y-%m-%d %H:%M}")
            try:
                if kind == "folder" and (reason := filing.why_not_a_song(path, terminal)):
                    console.print(f"[dim]Skipped: {reason}.[/dim]")
                    if not dry_run:
                        songs.remember_skipped(source, path, reason)
                    tally[reason] += 1
                    continue
                if dry_run:
                    console.print("Has singing: would be filed." if kind == "folder" else "Would be filed.")
                    tally["filed"] += 1
                    continue
                heard = filing.listen(path, recorded, songs, language, isolate, terminal,
                                      filing.format_chosen(path) if path in waiting else None)
                listened.append(heard)
                if path in waiting and (song := songs.noted(path).song):
                    filed_as(heard, Choice(song), source)
                    continue
                choice, ranked, candidates = filing.recognize(heard.lines, songs, settings.genius_token, terminal)
                if choice is None and kind != "named":
                    console.print("[dim]Not sure which song this is: I'll ask at the end.[/dim]")
                    unsure.append((heard, source, candidates, kind))
                    continue
                filed_as(heard, choice or _ask(ranked, candidates[0] if candidates else None, songs), source)
            except audio.AudioError as e:  # not audio, or damaged: say so, and go on with the others
                reason = str(e).splitlines()[-1] if str(e) else "ffmpeg couldn't decode it"
                console.print(f"[red]Can't read {escape(path.name)}: {escape(reason)}[/red]")
                tally["unreadable"] += 1

        for i, (heard, source, candidates, kind) in enumerate(unsure, 1):
            name = escape(heard.src.name) if kind != "waiting" else f"take recorded {heard.recorded:%Y-%m-%d %H:%M}"
            console.rule(f"Unsure {i} of {len(unsure)}: {name}")
            # Your songs may have grown since it was heard, so it may be clear now; Genius isn't asked again.
            choice, ranked, _ = filing.recognize(heard.lines, songs, settings.genius_token, terminal, candidates)
            # A take you recorded is kept (in Unsorted if need be); one found in a folder can be skipped.
            if choice is None and (choice := _ask(ranked, candidates[0] if candidates else None, songs,
                                                  can_skip=kind == "folder")) is None:
                songs.remember_skipped(source, heard.src, "you skipped it")
                tally["you skipped it"] += 1
                continue
            filed_as(heard, choice, source)
    finally:
        for heard in listened:  # those not filed: skipped, or you stopped
            heard.take.unlink(missing_ok=True)

    if len(recordings) > 1 or not paths or any(path.is_dir() for path in paths):  # a folder's skips are only told here
        _summarize(tally, dry_run)
    if tally["unreadable"]:
        raise typer.Exit(1)


@app.command(name="songs")
def list_songs(
    name: Annotated[str | None, typer.Argument(help="Show every take of this song.")] = None,
    library: LibraryOpt = None,
):
    """List your songs, or the takes of one song."""
    songs = _existing_library(library, config.load())
    catalog = songs.songs()
    if name:
        song = _find_song(songs, name)
        table = Table("#", "Recorded", "Length", title=escape(song), title_justify="left")
        for i, path in enumerate(catalog[song], 1):
            table.add_row(str(i), _when(path), _length(path))
        console.print(table)
        if original := songs.original(song):
            console.print(f"Rated against the melody of {escape(str(original))}.")
        console.print(f"[dim]{escape(str(songs.root / song))}[/dim]")
        return

    marked = {song for song in catalog if songs.has_original(song)}
    table = Table("Song", "Takes", "First", "Latest", *(["Original"] if marked else []))
    for song, takes in catalog.items():
        table.add_row(escape(song), str(len(takes)), *((_when(takes[0]), _when(takes[-1])) if takes else ("", "")),
                      *(["✓" if song in marked else ""] if marked else []))
    console.print(table)
    if unsorted := songs.unsorted():
        console.print(f"{len(unsorted)} take(s) waiting in [bold]{escape(str(songs.root / lib.UNSORTED))}[/bold]; "
                      "move them into a song folder to file them.")
    if waiting := songs.waiting():
        console.print(f"[yellow]{len(waiting)} take{'' if len(waiting) == 1 else 's'} waiting to be filed.[/yellow] "
                      f"File {'it' if len(waiting) == 1 else 'them'} with: zong add")


@app.command()
def play(
    name: Annotated[list[str], typer.Argument(help="The song; part of its name is enough.", show_default=False)],
    by_rating: Annotated[bool, typer.Option("--rating", help="Play your worst take, then your best.")] = False,
    by_pitch: Annotated[bool, typer.Option("--pitch", help="The same, by pitch alone.")] = False,
    by_timing: Annotated[bool, typer.Option("--timing", "--tempo", help="The same, by timing alone.")] = False,
    take: TakeOpt = None,
    library: LibraryOpt = None,
):
    """Play a song's first take, then its latest, to hear how far you've come."""
    from zong import player

    chosen = [key for key, on in (("overall", by_rating), ("pitch", by_pitch), ("timing", by_timing)) if on]
    if len(chosen) > 1 or (chosen and take):
        console.print("Choose one of --rating, --pitch, --timing and --take.")
        raise typer.Exit(1)
    key = chosen[0] if chosen else None
    settings = config.load()
    songs = _existing_library(library, settings)
    song = _find_song(songs, " ".join(name))  # quoted or not
    takes = songs.takes_of(song)
    if not takes:
        console.print(f"“{escape(song)}” has no takes yet.")
        raise typer.Exit(1)

    if key:
        marks = settings.marks()
        takes, ratings, _ = _rate_all(songs, song)
        rated = [(r.scores(marks)[key], number, take, r) for number, (take, r) in enumerate(zip(takes, ratings), 1)
                 if r and r.scores(marks)[key] is not None]
        if not rated:
            console.print(f"None of the takes of “{escape(song)}” could be rated on {key}.")
            raise typer.Exit(1)
        worst, best = min(rated, key=lambda r: r[:2]), max(rated, key=lambda r: r[:2])
        picks = [("worst", worst), ("best", best)] if len(rated) > 1 else [("only rated", worst)]
        picks = [(f"{which} take by {'rating' if key == 'overall' else key} ({number} of {len(takes)})", t,
                  f", {feedback.score_text(r, key, marks)}") for which, (_, number, t, r) in picks]
    elif take:
        _check_take(song, take, len(takes))
        picks = [(f"take {take} of {len(takes)}", takes[take - 1], "")]
    else:
        if len(takes) == 1:
            console.print("[dim]Only one take so far.[/dim]")
        picks = [(f"{'first' if n == 1 else 'latest'} take ({n} of {len(takes)})", takes[n - 1], "")
                 for n in dict.fromkeys([1, len(takes)])]

    for label, t, detail in picks:
        console.print(f"[green]▶[/green] [bold]{escape(song)}[/bold], {label}, recorded {_when(t.path)}{detail}")
        if not player.play(t.path, console):
            break


@app.command(name="replay")
def replay_take(
    name: Annotated[list[str], typer.Argument(help="The song; part of its name is enough.", show_default=False)],
    take: Annotated[int | None, typer.Option("--take", "-t", min=1, show_default=False,
                                             help="This take, numbered as `zong progress` numbers them. "
                                                  "[default: your latest]")] = None,
    port: Annotated[int, typer.Option(help="The port the page is on. [default: any that's free]",
                                      show_default=False)] = 0,
    library: LibraryOpt = None,
):
    """Replay a take over its song's melody: a page on this Mac plays the take, the melody of the song's original
    scrolls by as you sang it, with its words, and what you sang is drawn over it, as when singing along."""
    import webbrowser

    from zong import replay

    songs = _existing_library(library, config.load())
    song = _find_song(songs, " ".join(name))  # quoted or not
    again = f"zong original {shlex.quote(song)}"
    original = feedback.original_of(songs, song, terminal)
    if original is None:
        if not songs.has_original(song):
            console.print(f"“{escape(song)}” has no original to replay a take over. Set one: {escape(again)}")
        raise typer.Exit(1)
    if not original.contour:
        console.print(f"The original of “{escape(song)}” was set before Zong kept its melody all through "
                      f"(v0.9). Set it again: {escape(again)} --search, or with the recording.")
        raise typer.Exit(1)
    takes = songs.takes_of(song, melody=True)
    if not takes:
        console.print(f"“{escape(song)}” has no takes yet.")
        raise typer.Exit(1)
    number = take or len(takes)
    _check_take(song, number, len(takes))
    _check_models()
    [chosen] = _rate(songs, [takes[number - 1]], with_melody=True)  # its words, if it was filed without them
    try:
        with console.status(f"Laying the melody along take {number}…"):
            shown = originals.replay_of(song, number, len(takes), chosen, original)
    except audio.AudioError as e:
        console.print(f"[red]Can't read {escape(chosen.path.name)}: {escape(str(e))}[/red]")
        raise typer.Exit(1) from None
    try:
        server = replay.Server(shown, port)
    except OSError as e:
        console.print(f"[red]Can't use port {port}: {escape(e.strerror or str(e))}.[/red] Leave --port out, and "
                      "any free one is used.")
        raise typer.Exit(1) from None
    link = f"http://127.0.0.1:{server.server_port}/"
    console.print(f"[green]▶[/green] [bold]{escape(song)}[/bold], {escape(shown.take)}, over its melody: {link}")
    for note in originals.replay_notes(shown):
        console.print(note)
    console.print("[dim]The page plays the take, on this Mac. Ctrl+C stops.[/dim]")
    webbrowser.open(link)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


@app.command()
def tune(
    name: Annotated[list[str] | None, typer.Argument(help="The tuning; part of its name is enough: "
                                                          + ", ".join(t.name for t in tuner.TUNINGS) + ".",
                                                     show_default=False)] = None,
    device: Annotated[str | None, typer.Option(envvar="ZONG_DEVICE", show_default=False,
                                               help="Input device number or name (see `zong devices`).")] = None,
):
    """Tune your guitar: pluck a string, and see which way to turn it. Standard tuning unless you name another
    (zong tune drop d); ←/→ go from one to the next, and m to the next microphone. Nothing is recorded."""
    import sounddevice as sd

    try:
        tuning = tuner.find(" ".join(name)) if name else tuner.TUNINGS[0]
    except tuner.UnknownTuning as e:
        console.print(f"“{escape(e.name)}” {'could be' if e.matches else 'is none of'} these tunings:")
        for known in tuner.TUNINGS:
            if not e.matches or known.name in e.matches:
                console.print(f"  {known.name}  [dim]{' '.join(known.strings)}[/dim]")
        raise typer.Exit(1) from None
    if not _interactive():
        console.print("zong tune shows the tuner in a terminal: run it in one.")
        raise typer.Exit(1)
    device = device or config.load().device
    try:
        tuner.run(console, tuning, int(device) if device and device.isdigit() else device)
    except (ValueError, sd.PortAudioError) as e:
        console.print(f"[red]Can't listen to “{escape(device or 'your default microphone')}”: {escape(str(e))}."
                      "[/red] Plug it in, or pick another microphone with `zong init` or --device.")
        raise typer.Exit(1) from None


@app.command()
def progress(
    name: Annotated[list[str], typer.Argument(help="The song; part of its name is enough.", show_default=False)],
    take: TakeOpt = None,
    lines: Annotated[bool, typer.Option("--lines", help="How each line of the song went in your latest takes, "
                                                        "against its original's melody.")] = False,
    library: LibraryOpt = None,
):
    """Rate every take of a song, from first to latest; or show one take, or each line, in detail."""
    settings = config.load()
    marks = settings.marks()
    songs = _existing_library(library, settings)
    song = _find_song(songs, " ".join(name))  # quoted or not
    if not songs.songs()[song]:
        console.print(f"“{escape(song)}” has no takes yet.")
        raise typer.Exit(1)
    if take and lines:
        console.print("Choose one of --take and --lines.")
        raise typer.Exit(1)
    if take:
        _show_take(songs, song, take, marks)
        return
    if lines:
        _show_lines(songs, song, marks)
        return
    takes, ratings, original = _rate_all(songs, song)

    table = Table("#", "Recorded", "Rating", "Pitch", "Timing", title=escape(song), title_justify="left")
    for number, (one, r) in enumerate(zip(takes, ratings), 1):
        recorded = _when(one.path) + (" [dim]sung along[/dim]" if one.sung_along else "")
        if r is None:
            table.add_row(str(number), recorded, "–", "–", "–")
            continue
        s = r.scores(marks)
        if s["pitch"] is None:
            pitch = "–"
        elif r.comparison:
            pitch = f"{s['pitch']:.1f}  [dim]{r.comparison.typical:.0f}¢ off · {feedback.lean(r.comparison.lean)}[/dim]"
        else:
            lean = "" if r.metrics.pitch_lean_cents is None else f" · {feedback.lean(r.metrics.pitch_lean_cents)}"
            pitch = (f"{s['pitch']:.1f}  [dim]{r.metrics.pitch_cents:.0f}¢ off{' the scale' if original else ''}"
                     f"{lean}[/dim]")
        timing = "–" if s["timing"] is None or r.metrics.tempo_spread is None else f"{s['timing']:.1f}  [dim]±{100 * r.metrics.tempo_spread:.1f}%[/dim]"
        overall = "–" if s["overall"] is None else f"[bold]{s['overall']:.1f}[/bold]"
        table.add_row(str(number), recorded, overall, pitch, timing)
    console.print(table)

    overall = [(n, score) for n, (take, r) in enumerate(zip(takes, ratings), 1)
               if r and not take.sung_along and (score := r.scores(marks)["overall"]) is not None]
    if len(overall) > 1:
        best_number, best = max(overall, key=lambda o: (o[1], o[0]))
        console.print(f"Rating {_sparkline([score for _, score in overall])} {overall[0][1]:.1f} → "
                      f"{overall[-1][1]:.1f} since your first take; best {best:.1f} (take {best_number}).")
    compared = feedback.compared(takes, ratings)
    if compared:
        number, _, comparison = compared[-1]
        console.print(f"\n[bold]Take {number}[/bold] against the melody:")
        _melody_feedback(comparison)
        if len(compared) > 1:
            console.print()
            _lines_summary(song, [c for _, _, c in compared], original)
        console.print()
    if original:
        console.print("[dim]Pitch: “off” is how far your lines typically are from the original's melody, either way "
                      "(that's what's rated), and “under” or “over” where they typically sit, in cents (100¢ = a "
                      "semitone). Timing: how steady your tempo is. Scores are out of 10.[/dim]")
    else:
        console.print("[dim]Pitch: “off” is how far your held notes typically are from the song's scale, either way "
                      "(that's what's rated), and “under” or “over” where they typically sit, against your "
                      "instrument's tuning. Timing: how steady your tempo is. Scores are out of 10.[/dim]")
    console.print(f"[dim]One take in detail: zong progress {escape(shlex.quote(song))} --take N[/dim]")


def _check_take(song: str, number: int, count: int) -> None:
    if number > count:
        console.print(f"“{escape(song)}” has {count} take{'' if count == 1 else 's'}: "
                      f"--take goes from 1 to {count}.")
        raise typer.Exit(1)


def _show_take(songs: Library, song: str, number: int, marks: zong_core.Marks) -> None:
    """One take's rating, and what stands out against the song's original if it has one."""
    original = feedback.original_of(songs, song, terminal)
    takes = songs.takes_of(song, melody=original is not None)
    _check_take(song, number, len(takes))
    [take] = _rate(songs, [takes[number - 1]], with_melody=original is not None)  # only this one, if need be
    console.print(f"[bold]{escape(song)}[/bold], take {number} of {len(takes)}, recorded {_when(take.path)} "
                  f"({_length(take.path)})")
    _take_report(feedback.rated(take.metrics, take.melody, original), [], marks, original)
    console.print(f"[dim]{escape(str(take.path))}[/dim]")


def _takes_compared(count: int) -> str:
    return "your take compared" if count == 1 else f"your last {count} takes compared"


def _typically(history: melody.History) -> str:
    """Where a line is typically sung against the melody: "95¢ under", "12¢ over"."""
    return "0¢" if round(history.typical) == 0 else feedback.lean(history.typical)


def _off_note(history: melody.History) -> str:
    """How a line often off the melody is sung: "typically 95¢ under · under in 6 of 8 takes"."""
    side = "under" if history.typical < 0 else "over"
    return f"typically {_typically(history)} · {side} in {history.same_side} of {len(history.compared)} takes"


def _close_note(history: melody.History) -> str:
    """How one of the lines closest to the melody is sung: "typically 12¢ off · within 20¢ in 3 of 4 takes"."""
    return (f"typically {history.distance:.0f}¢ off · within {melody.CLOSE_CENTS}¢ in {history.close} of "
            f"{len(history.compared)} takes")


LINES_AGAINST = ("Each line against the melody moved to where the rest of its take sits: a take sung under throughout "
                 "is told so, and doesn't put all its lines off.")


def _lines_summary(song: str, comparisons: list[melody.Comparison], original: lib.Original) -> None:
    """The song's lines often off the melody in the latest takes, and those closest to it."""
    histories = melody.history(comparisons, original.melody)
    off, close = melody.often_off(histories), melody.closest_across(histories)
    console.print(f"[bold]Line by line[/bold], {_takes_compared(len(comparisons))} with the melody:")
    if off:
        console.print("Often off it:")
        for h in off:
            console.print(f"  “{escape(_shorten(h.text))}”  {_off_note(h)}")
    else:
        console.print("No line is often off it.")
    if close:
        console.print("Closest to it:")
        for h in close:
            console.print(f"  “{escape(_shorten(h.text))}”  {_close_note(h)}")
    quoted = escape(shlex.quote(song))
    console.print(f"[dim]{LINES_AGAINST} Every line: zong progress {quoted} --lines[/dim]")


def _line_trend(history: melody.History, marks: zong_core.Marks) -> str:
    """How close to the melody each take sang a line, scored as pitch is (· where it wasn't compared)."""
    return "".join("·" if cents is None else _sparkline([_melody_score(cents, marks)]) for cents in history.cents)


def _melody_score(cents: float, marks: zong_core.Marks) -> float:
    return rating.scores(rating.Metrics(None, None), marks, melody_cents=abs(cents))["pitch"] or 0.0


def _song_compared(songs: Library, song: str) -> tuple[list[tuple[int, Take, melody.Comparison]], lib.Original]:
    """The song's latest takes compared with its original's melody (see feedback.compared()), and that original. Says why
    and stops when there are none."""
    if not songs.has_original(song):
        console.print(f"“{escape(song)}” has no original, so there's no melody to follow its lines "
                      f"against. Give it one: zong original {escape(shlex.quote(song))}")
        raise typer.Exit(1)
    takes, ratings, original = _rate_all(songs, song)
    if original is None:  # analyzed by an older version: _original() said to set it again
        raise typer.Exit(1)
    compared = feedback.compared(takes, ratings)
    if not compared:
        console.print(f"None of the takes of “{escape(song)}” could be compared with its original's melody: too few "
                      "of their lines matched it.")
        raise typer.Exit(1)
    return compared, original


def _show_lines(songs: Library, song: str, marks: zong_core.Marks) -> None:
    """How each of the song's lines went in the latest takes compared with its original's melody."""
    compared, original = _song_compared(songs, song)
    histories = melody.history([c for _, _, c in compared], original.melody)
    off = {id(h) for h in melody.often_off(histories, most=len(histories))}
    close = {id(h) for h in melody.closest_across(histories)}
    first, last = compared[0][0], compared[-1][0]
    table = Table("Line", "Pitch", "Takes", "Take by take" if first == last else f"Takes {first}–{last}",
                  title=f"{escape(song)}, line by line: {_takes_compared(len(compared))} with the melody",
                  title_justify="left")
    for h in histories:
        pitch = f"{h.distance:.0f}¢ off · {feedback.lean(h.typical)}"
        if id(h) in off:
            pitch = f"[yellow]{pitch}[/yellow]"
        elif id(h) in close:
            pitch = f"[green]{pitch}[/green]"
        table.add_row(f"“{escape(_shorten(h.text, 44))}”", pitch, str(len(h.compared)), _line_trend(h, marks))
    console.print(table)
    console.print(f"[dim]{LINES_AGAINST} Pitch: how far from it the takes that sang the line typically sang it, either "
                  "way, and where they typically sang it, in cents (100¢ = a semitone). Once 3 takes have sung a line: "
                  f"in yellow, the lines often off it ({melody.OFTEN_OFF_CENTS}¢ or more, on the same side in most "
                  "takes), and in green, the 3 closest to it. Take by take: how close each take sang it, scored as pitch "
                  "is, oldest first (· where it wasn't sung, or not heard).[/dim]")


@app.command("reference", hidden=True)  # what it was called until v0.17
@app.command()
def original(
    targets: Annotated[list[str] | None, typer.Argument(
        metavar="[RECORDING] [SONG]", show_default=False,
        help="A recording of one of your songs (e.g. the original), or a link to one (YouTube…), and the song (part "
             "of its name is enough). Give only the recording and the song is recognized; only the song, and it says "
             "what it's rated against (and offers to look for the original).")] = None,
    search: Annotated[bool, typer.Option("--search", help="Look for the original on YouTube, even if the song has "
                                                          "one already. Needs yt-dlp: brew install yt-dlp")] = False,
    remove: Annotated[bool, typer.Option("--remove", help="Rate the song against its scale again.")] = False,
    tab: Annotated[Path | None, typer.Option(
        "--tab", metavar="FILE", show_default=False,
        help="A tab of the song with its melody (a Guitar Pro .gp file, as Songsterr saves them): singing along, on "
             "zong serve's page, then goes by the notes it writes instead of those heard in the recording.")] = None,
    songsterr: Annotated[bool, typer.Option(
        "--songsterr", help="Get the tab from Songsterr instead: open the song's tab on songsterr.com, and click the To "
                            "Zong bookmark (the page this opens shows how to add it).")] = False,
    track: Annotated[str | None, typer.Option(
        "--track", metavar="NAME", show_default=False,
        help="With --tab or --songsterr: the tab's track to sing along to, by part of its name (e.g. lead, or the "
             "singer's), instead of the one found to follow the melody best.")] = None,
    no_tab: Annotated[bool, typer.Option("--no-tab", help="Sing along to the melody heard in the recording "
                                                          "again.")] = False,
    new: Annotated[bool, typer.Option(
        "--new", help="Add the song named, to learn it before recording a take of it: a take is then recognized by its "
                      "original's lyrics.")] = False,
    batch: Annotated[bool, typer.Option(
        "--batch", help="Several songs in one go, each named on its own (quoted), or else all those without an "
                        "original: you pick each one's on YouTube first, then each is downloaded and "
                        "followed, its lyrics got from Genius and its tab from Songsterr, without asking again.")] = False,
    library: LibraryOpt = None,
    language: LanguageOpt = None,
):
    """Rate a song's pitch against the melody of a recording of it, instead of against its scale.

    Your notes are then compared with the ones sung on the same words, in your
    instrument's key, and the lines furthest from the melody are pointed out.
    """
    if batch:
        if remove or tab or songsterr or no_tab or track or search or new:
            console.print("--batch finds each song's original and Songsterr's tab of it: give it only song names.")
            raise typer.Exit(1)
        return _batch_originals(targets or [], library, language)
    targets = targets or []
    links = [t for t in targets if re.match(r"https?://", t)]
    files = [Path(t).expanduser() for t in targets if t not in links and Path(t).expanduser().is_file()]
    words = [t for t in targets if t not in links and not Path(t).expanduser().is_file()]
    if missing := [t for t in words if "/" in t or Path(t).suffix.lower() in filing.AUDIO_SUFFIXES]:  # song names have no "/"
        console.print(f"There's no recording at {escape(missing[0])}.")
        raise typer.Exit(1)
    if len(files) + len(links) > 1:
        console.print("Give one recording at a time.")
        raise typer.Exit(1)
    name = " ".join(words) or None  # a song name left unquoted
    recording, link = (files[0] if files else None), (links[0] if links else None)
    settings = _settings() if (recording or link or search or new) and not remove else config.load()
    songs = Library(library or Path(settings.library)) if new else _existing_library(library, settings)
    if new:
        if remove or no_tab or not name:
            console.print("--new adds a song: name it, e.g. zong original --new 'Harbor Lights'")
            raise typer.Exit(1)
        return _new_song(songs, name, recording, link, tab, songsterr, track, language, settings)
    song = _find_song(songs, name) if name else None
    if song is None and not (recording or link):
        console.print("Name the song, e.g. zong original harbor --remove")
        raise typer.Exit(1)
    if remove:
        had = songs.remove_original(song)
        console.print(f"“{escape(song)}” is rated against its scale again." if had
                      else f"“{escape(song)}” has no original.")
        return
    if sum(map(bool, (tab, songsterr, no_tab))) > 1:
        console.print("Give one of --tab, --songsterr and --no-tab.")
        raise typer.Exit(1)
    if track is not None and not (tab or songsterr):
        console.print("--track picks one of the tracks of a tab: give it with --tab or --songsterr.")
        raise typer.Exit(1)
    if tab and not tab.expanduser().is_file():
        console.print(f"There's no tab at {escape(str(tab))}.")
        raise typer.Exit(1)
    if (tab or songsterr or no_tab) and not (recording or link or search):
        _set_tab(songs, song, None if no_tab else "songsterr" if songsterr else tab.expanduser(), track)
        return
    if not (recording or link or search):
        if current := songs.original(song):
            console.print(f"“{escape(song)}” is rated against the melody of {escape(str(current))} "
                          f"(set {current.added:%Y-%m-%d}).")
            feedback.original_of(songs, song, terminal)  # says so if it needs setting again
            if current.lyrics and current.lyrics.get("lines"):
                console.print(f"[dim]Singing along shows its lyrics from {escape(current.lyrics['from'])}[/dim]",
                              soft_wrap=True)
            return
        console.print(f"“{escape(song)}” has no original, so it's rated against its scale.")
        if not youtube.available():
            console.print(f"To rate it against the original's melody: zong original {escape(shlex.quote(song))} "
                          "<recording>. Or install yt-dlp (brew install yt-dlp), to find the original on YouTube.")
            return
        if not Confirm.ask("Look for the original on YouTube?", default=True):
            return
        settings, search = _settings(), True
    if (link or search) and not youtube.available():
        console.print("Getting a recording from YouTube needs yt-dlp: brew install yt-dlp")
        raise typer.Exit(1)
    if not songs.songs():
        console.print("You have no songs yet. To add one before recording a take of it: zong original --new <song>")
        raise typer.Exit(1)

    song = _set_original(songs, song, recording, link, search, language, settings)
    if song and (tab or songsterr):
        _set_tab(songs, song, "songsterr" if songsterr else tab.expanduser(), track)


def _set_original(songs: Library, song: str | None, recording: Path | None, link: str | None, search: bool,
                  language: str | None, settings: config.Config) -> str | None:
    """Follows the recording, or the link's, or the one you pick on YouTube, and keeps it as the song's original (of the
    one it's recognized as, if none is named). The song, or None if you changed your mind."""
    with tempfile.TemporaryDirectory(prefix="zong-") as scratch:  # a download is deleted once it's analyzed
        title = None
        try:
            if search and (link := _pick_original(song, songs)) is None:
                console.print("Nothing was changed.")
                return None
            if link:
                with console.status("Downloading the recording…"):
                    recording, title = youtube.download(link, Path(scratch))
        except youtube.YouTubeError as e:
            console.print(f"[red]Couldn't get it from YouTube: {escape(str(e))}[/red]")
            raise typer.Exit(1) from None
        sung, contour, stems = _follow_melody(recording, title or recording.name, language)
    song = _original_for(sung.lines, song, songs)
    if song is None:
        console.print("Nothing was changed.")
        return None
    originals.keep(songs, song, sung, contour, stems, link or lib.tilde(recording), title or recording.name, title,
                   settings.genius_token, terminal)
    if songs.takes_of(song):
        console.print(f"See how your takes compare: zong progress {escape(shlex.quote(song))}")
    else:
        console.print("Sing along to it in the Sing tab of zong serve's page. A take you record is filed under it.")
    return song


def _new_song(songs: Library, name: str, recording: Path | None, link: str | None, tab: Path | None, songsterr: bool,
              track: str | None, language: str | None, settings: config.Config) -> None:
    """`zong original --new`: adds the song, unless its original isn't set in the end."""
    if not recording and not youtube.available():
        console.print("Getting a recording from YouTube needs yt-dlp: brew install yt-dlp")
        raise typer.Exit(1)
    if tab and not tab.expanduser().is_file():
        console.print(f"There's no tab at {escape(str(tab))}.")
        raise typer.Exit(1)
    if there := songs.find_song(name):
        console.print(f"You already have “{escape(there)}”. To set its original: zong original {escape(shlex.quote(there))} "
                      "--search")
        raise typer.Exit(1)
    try:
        song = songs.add_song(name)
    except ValueError as e:
        console.print(str(e))
        raise typer.Exit(1) from None
    try:
        kept = _set_original(songs, song, recording, link, not (recording or link), language, settings)
    finally:
        if not songs.has_original(song):
            songs.remove_song(song)
    if kept and (tab or songsterr):
        _set_tab(songs, song, "songsterr" if songsterr else tab.expanduser(), track)


def _batch_originals(names: list[str], library: Path | None, language: str | None) -> None:
    """`zong original --batch`: the songs named (each one argument), or all without an original. Every question is
    asked first (which video is each one's original), then each is downloaded, followed and kept, with its lyrics
    from Genius and its tab from Songsterr, unattended. A song that fails is said so, and the others go on."""
    settings = _settings()
    songs = _existing_library(library, settings)
    if not youtube.available():
        console.print("Getting the originals from YouTube needs yt-dlp: brew install yt-dlp")
        raise typer.Exit(1)
    wanted = list(dict.fromkeys(_find_song(songs, name) for name in names)) if names \
        else [song for song in songs.songs() if not songs.has_original(song)]
    if not wanted:
        console.print("All your songs have an original. Name the ones to set again: "
                      "zong original --batch 'Song one' 'Song two'")
        return
    console.print(f"Pick the original of each of {len(wanted)} song{'s' if len(wanted) > 1 else ''}; then they're "
                  "got and followed one after another, without asking again.")
    picked: list[tuple[str, str]] = []
    for n, song in enumerate(wanted, 1):
        console.rule(f"{n}/{len(wanted)}  {escape(song)}", align="left")
        try:
            link = _pick_original(song, songs)
        except youtube.YouTubeError as e:
            console.print(f"[red]Couldn't search YouTube: {escape(str(e))}[/red]")
            link = None
        if link:
            picked.append((song, link))
        else:
            console.print(f"“{escape(song)}” is passed over.")
    done, failed, untabbed = [], [], []
    for n, (song, link) in enumerate(picked, 1):
        console.rule(f"{n}/{len(picked)}  {escape(song)}", align="left")
        with tempfile.TemporaryDirectory(prefix="zong-") as scratch:
            try:
                with console.status("Downloading the recording…"):
                    recording, title = youtube.download(link, Path(scratch))
                sung, contour, stems = _follow_melody(recording, title or recording.name, language)
            except youtube.YouTubeError as e:
                console.print(f"[red]Couldn't get it from YouTube: {escape(str(e))}[/red]")
                failed.append(song)
                continue
            except typer.Exit:  # said why
                failed.append(song)
                continue
        if originals.sings_something_else(songs, song, sung)[0]:
            console.print(f"[yellow]Its lyrics hardly match your takes of “{escape(song)}”: it isn't kept.[/yellow] "
                          f"To keep it anyway: zong original {escape(shlex.quote(song))} {escape(link)}")
            failed.append(song)
            continue
        originals.keep(songs, song, sung, contour, stems, link, title or link, title, settings.genius_token, terminal)
        done.append(song)
        if not _tab_from_songsterr(songs, song, songs.original(song).contour, wait=False):
            untabbed.append(song)
    console.rule()
    console.print(f"[green]✓[/green] {len(done)} of {len(wanted)} songs now have an original."
                  if done else "No original was set.")
    if failed:
        console.print(f"[red]Not set:[/red] {escape(', '.join(failed))}")
    if untabbed:
        console.print("Songsterr had no tab that fits for "
                      + ", ".join(f"“{escape(song)}”" for song in untabbed)
                      + ": pick one yourself with zong original <song> --songsterr")


def _set_tab(songs: Library, song: str, file: Path | Literal["songsterr"] | None, track: str | None = None) -> None:
    """Lays a tab's melody over the song's original, to sing along to its notes: a Guitar Pro file's, or
    one from Songsterr; None goes back to the melody heard in the recording. `track`: only its tracks with that in
    their name."""
    from zong import tab as tabs

    current = songs.original(song)
    if file is None:
        if current and current.tab:
            songs.set_tab(song, None)
            originals.time_lyrics(songs, song)
            console.print(f"Singing along to “{escape(song)}” follows the melody of its recording again.")
        else:
            console.print(f"“{escape(song)}” has no tab.")
        return
    if not (current and current.contour):
        console.print(f"A tab is laid over the song's original, and “{escape(song)}” has none kept: set it "
                      f"first, with zong original {escape(shlex.quote(song))} --search, or with the recording.")
        raise typer.Exit(1)
    if file == "songsterr":
        _tab_from_songsterr(songs, song, current.contour, track)
        return
    try:
        with console.status("Finding the melody in the tab…"):
            placed = tabs.place(tabs.tracks(file), current.contour, track)
    except tabs.TabError as e:
        console.print(f"[red]Can't read {escape(file.name)}: {escape(str(e))}.[/red]")
        raise typer.Exit(1) from None
    if placed is None:
        console.print(f"[red]{escape(originals.not_the_melody(file.name, song, track))}[/red]")
        raise typer.Exit(1)
    console.print(f"[green]✓[/green] {escape(originals.keep_tab(songs, song, placed, lib.tilde(file), file.name))}")


def _tab_from_songsterr(songs: Library, song: str, contour: list, track: str | None = None, wait: bool = True) -> bool:
    """Lays Songsterr's tab of the song over its recording, as found by its API, or else waits for the To Zong
    bookmark to send one from songsterr.com (`wait`); a tab that doesn't fit is said so, and it waits for another.
    Whether one was kept."""
    import webbrowser

    from zong import songsterr, tab as tabs

    def lay(tab) -> tuple[str | None, str]:
        return originals.lay_songsterr(songs, song, tab, contour, track, terminal)

    def received(sent) -> tuple[bool, str]:
        try:
            said, message = lay(songsterr.song(sent))
        except tabs.TabError as e:
            said, message = None, f"Can't read it: {e}."
        if said:
            console.print(f"[green]✓[/green] {escape(said)}")
            return True, f"✓ {said}"
        console.print(f"[red]{escape(message)}[/red] Waiting for another tab (Ctrl+C stops).")
        return False, f"{message} Try another tab of it."

    artist = songs.artist(song)
    query = f"{artist} {song}" if artist else song
    # Songsterr is asked first; the bookmark is for when it doesn't answer, or has the song under another name.
    said, why = originals.find_on_songsterr(songs, song, contour, track, terminal)
    if said:
        console.print(f"[green]✓[/green] {escape(said)}")
        return True
    if not wait:
        console.print(f"[yellow]{escape(why.rstrip('.'))}.[/yellow]")
        return False
    console.print(f"[yellow]{escape(why.rstrip('.'))}.[/yellow] Pick the tab yourself:")
    try:
        server = songsterr.Waiting(songsterr.PORT, songsterr.page(song, query), received)
    except OSError as e:
        console.print(f"[red]Can't wait for a tab on port {songsterr.PORT}: {escape(e.strerror or str(e))}.[/red] "
                      "Is another zong original --songsterr waiting?")
        raise typer.Exit(1) from None
    local = f"http://127.0.0.1:{songsterr.PORT}/"
    console.print(f"Open the tab of “{escape(song)}” on songsterr.com, and click the [bold]To Zong[/bold] bookmark "
                  f"(the page that just opened shows how to add it: {local}). Ctrl+C stops.")
    webbrowser.open(local)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    if not server.done:
        console.print("Nothing was changed.")
    return bool(server.done)


def _pick_original(song: str, songs: Library) -> str | None:
    """The link of the video you say is the song's original recording, among those YouTube finds for it. When it
    isn't there (the song's artist is wrong, or unknown), you can say who sings the original, and it looks again:
    that artist is then kept for the song, once you pick one of the videos found."""
    known = artist = songs.artist(song)
    while True:
        query = f"{artist} {song}" if artist else song
        with console.status(f"Looking for “{escape(query)}” on YouTube…"):
            videos = youtube.search(f"{query} official audio")
        if videos:
            console.print("[bold]Which one is the original?[/bold] (a live or acoustic version has another melody)")
        else:
            console.print(f"YouTube found nothing for “{escape(query)}”.")
        answer = _pick_video(videos)
        if isinstance(answer, youtube.Video):
            if artist != known:
                songs.save_artist(song, artist)
                console.print(f"Saved {escape(artist)} as the artist of “{escape(song)}”.")
            return answer.url
        if not answer:
            return None
        artist = answer


def _pick_video(videos: list[youtube.Video]) -> youtube.Video | str | None:
    """The video you pick, or else the artist you'd look for instead (None: neither)."""
    about = [" · ".join(part for part in (video.channel, feedback.clock(video.seconds) if video.seconds else None, video.description)
                        if part) for video in videos]
    if _interactive():
        chosen = widgets.pick(console, [video.title for video in videos] + ["Search again with another artist…",
                                                                            "None of these"], details=about + ["", ""])
        if chosen < len(videos):
            return videos[chosen]
        return _input("Who sings the original? ", []) or None if chosen == len(videos) else None
    for i, (video, line) in enumerate(zip(videos, about), 1):
        console.print(f"  {i}. {escape(video.title)}")
        console.print(Text(f"     {line}", "dim", no_wrap=True, overflow="ellipsis"))
    prompt = ("Number to download, an artist to search for instead, or Enter to cancel: " if videos
              else "Another artist to search for, or Enter to cancel: ")
    while answer := _input(prompt, []):
        if not (videos and answer.isdigit()):
            return answer
        if 1 <= int(answer) <= len(videos):
            return videos[int(answer) - 1]
        console.print(f"Type a number from 1 to {len(videos)}.")
    return None


def _follow_melody(recording: Path, name: str, language: str | None) -> tuple[melody.Melody, list, "isolate.Stems"]:
    """originals.follow(); says why and stops if the recording can't be read, or there isn't enough singing to follow."""
    try:
        return originals.follow(recording, language, terminal)
    except audio.AudioError as e:
        console.print(f"[red]Can't read {escape(name)}: {escape(str(e).splitlines()[-1] if str(e) else '')}[/red]")
    except originals.TooFewWords as e:
        console.print(f"[red]Heard only {e.words} words sung in {escape(name)}: too few to follow its melody.[/red]")
    raise typer.Exit(1)


def _original_for(lines: list[str], named: str | None, songs: Library) -> str | None:
    """Which of your songs a recording is the original of, going by its lyrics: the one named, unless its lyrics
    don't match your takes of it and you'd rather not; else the one they match, if you agree; else the one
    you say. None if you change your mind."""
    ranked = songs.match(lines)
    likeliest = ranked[0][0] if lib.is_confident(lines, ranked) else None
    if named:
        if dict(ranked).get(named, 0.0) >= zong_core.limits().match_score or not any(t.transcript for t in songs.takes_of(named)):
            return named
        console.print(f"[yellow]Its lyrics sound like “{escape(likeliest)}”, not “{escape(named)}”.[/yellow]" if likeliest
                      else f"[yellow]Its lyrics hardly match your takes of “{escape(named)}”.[/yellow]")
        return named if Confirm.ask(f"Use it for “{escape(named)}” anyway?", default=False) else None
    if likeliest and Confirm.ask(f"It sounds like “{escape(likeliest)}”. Rate that song against it?", default=True):
        return likeliest
    options = [song for song, score in ranked[:3] if score > 0.03 and song != likeliest]
    console.print("[bold]Which of your songs is it?[/bold]")
    while _interactive():
        chosen = widgets.pick(console, options + ["Another of your songs…", "Cancel"], 0,
                              [""] * len(options) + ["type its name (Tab completes)", ""])
        if chosen != len(options):
            return options[chosen] if chosen < len(options) else None
        if (name := _input("Song name (Enter to go back): ", list(songs.songs()))) and (song := _song_named(songs, name)):
            return song
        if name:
            console.print(f"You have no song called “{escape(name)}”.")
    for i, option in enumerate(options, 1):
        console.print(f"  {i}. {escape(option)}")
    while answer := _input("Number, song name (Tab completes), or Enter to cancel: ", list(songs.songs())):
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return options[int(answer) - 1]
        if song := _song_named(songs, answer):
            return song
        console.print(f"You have no song called “{escape(answer)}”.")
    return None


@app.command()
def serve(
    port: Annotated[int, typer.Option(help="The port the page is on.")] = phone.PORT,
    later: Annotated[bool, typer.Option("--later", help="Only receive the takes: they wait to be filed by `zong add`, "
                                                        "as with `zong rec --later`.")] = False,
    library: LibraryOpt = None,
    language: LanguageOpt = None,
):
    """Record from your phone: open the page this puts up on your Wi-Fi. Each take you record there is sent here and
    filed, and the page shows how it rated (and asks which song it is, when that isn't clear). It can also play a
    song's original to sing along to, your pitch drawn over its melody, replay a take over that melody
    as `zong replay` does, and tune your guitar, as `zong tune` does."""
    settings = _settings()
    songs = Library(library or Path(settings.library), settings.take_format)
    lock = filing.recover(songs)  # noqa: F841 (held until this stops)
    cert, key, secret = phone.credentials(config.PATH.parent / "phone")
    links = [f"https://{address}:{port}/?key={secret}" for address in phone.addresses()]
    session = phone.Session()
    filer = None if later else filing.Filer(songs, settings, session, language, terminal)
    from zong import along

    for song in originals.sung_along(songs):  # originals set before their lyrics were looked for
        if "text" not in (songs.original(song).lyrics or {}):  # none yet, or kept before their text was
            originals.write_lyrics(songs, song, settings.genius_token, terminal)
    for song in originals.outdated_tabs(songs):
        originals.refresh_tab(songs, song, terminal)
    sing = along.Session(lambda title: originals.to_sing_along(songs, title), originals.sung_along(songs),
                         started=lambda title: console.print(f"[green]♪[/green] {datetime.now():%H:%M} Singing along "
                                                             f"to {escape(title)} from your phone"))

    def received(raw: Path, seconds: float, waiting: int) -> None:
        if filer:
            console.print(f"[green]✓[/green] {datetime.now():%H:%M} A take from your phone ({feedback.clock(seconds)})")
            filer.takes.put(raw)
        else:
            console.print(f"[green]✓[/green] {datetime.now():%H:%M} A take from your phone ({feedback.clock(seconds)}): "
                          f"{waiting} waiting to be filed")

    def replaying(title: str, number: int) -> None:
        console.print(f"[green]▶[/green] {datetime.now():%H:%M} Replaying take {number} of {escape(title)} on your "
                      "phone")

    try:
        server = phone.Server(songs, secret, cert, key, port, received, session, filing=filer is not None, sing=sing,
                              replay=originals.replayed(songs, replaying), marks=settings.marks, settings=settings)
    except OSError as e:
        console.print(f"[red]Can't use port {port}: {escape(e.strerror or str(e))}.[/red] "
                      f"Try another: zong serve --port {port + 1}")
        raise typer.Exit(1) from None
    console.print("[bold]On your phone, open this page[/bold] (on the same Wi-Fi as this Mac):")
    console.print(_qr(phone.code(links[0], cert)))
    console.print(links[0], soft_wrap=True)
    if len(links) > 1:
        console.print("[dim]If your phone is on another of this Mac's networks: " + ", ".join(links[1:]) + "[/dim]",
                      soft_wrap=True)
    console.print("[dim]Your phone will warn that the connection isn't private: the page uses a certificate of "
                  "Zong's own, which it doesn't know. Go on anyway (Advanced, then Proceed). If macOS asks whether "
                  "to accept incoming connections, allow them.[/dim]")
    if filer:
        console.print("The takes you record there are filed here as they come, and the page shows how they rated. "
                      "Ctrl+C stops.")
        filer.start()
    else:
        console.print("The takes you record there wait here to be filed: file them with [bold]zong add[/bold]. "
                      "Ctrl+C stops.")
    console.print("[dim]Tune, on the page, tunes your guitar, as zong tune does: in standard, drop D and other "
                  "tunings.[/dim]")
    if sing.titles:
        console.print("[dim]Sing, on the page, plays a song's original in your headphones, and draws your "
                      "pitch over its melody as you sing along.[/dim]")
        console.print("[dim]Replay, on the page, plays one of your takes of those songs, with what you sang drawn "
                      "over the melody.[/dim]")
    elif any(songs.has_original(s) for s in songs.songs()):
        console.print("[dim]To sing along to a song on the page, set its original again (zong original <song> "
                      "--search, or with the recording): originals set before v0.9 kept the melody's notes, not "
                      "the recording.[/dim]")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.close_pages()  # the page on the phone closes, or says this stopped
        server.server_close()
        session.stop()  # a question left unanswered: the take waits to be filed
        if filer:
            filer.takes.put(None)
            if filer.busy:
                console.print("Finishing the take being filed… (Ctrl+C again stops now: it will wait to be filed)")
            try:
                filer.join()
            except KeyboardInterrupt:
                pass
    if waiting := len(songs.waiting()):
        console.print(f"{waiting} take{'' if waiting == 1 else 's'} waiting to be filed. "
                      f"File {'it' if waiting == 1 else 'them'} with: zong add")


def _qr(text: str) -> Text:
    """A QR code of `text`, two rows of it per line of characters, dark on light whatever the terminal's colors."""
    import segno

    rows = [list(row) for row in segno.make(text, error="l").matrix_iter(border=2)]
    rows += [[0] * len(rows[0])] * (len(rows) % 2)
    code = Text()
    for top, bottom in zip(rows[::2], rows[1::2]):
        for dark_top, dark_bottom in zip(top, bottom):
            code.append("▀", style=f"{'#000000' if dark_top else '#ffffff'} on {'#000000' if dark_bottom else '#ffffff'}")
        code.append("\n")
    return code


@app.command()
def devices():
    """List the microphones and audio interfaces you can record from."""
    import sounddevice as sd

    chosen = os.environ.get("ZONG_DEVICE") or config.load().device  # what `zong rec` records from
    default = sd.default.device[0]
    connections = microphones.connections()
    for i, dev in enumerate(sd.query_devices()):
        if dev["max_input_channels"] > 0:
            in_use = chosen in (str(i), dev["name"]) if chosen else i == default
            marker = "[green]*[/green]" if in_use else " "
            kind = microphones.describe(connections.get(dev["name"], ""))
            console.print(f"{marker} {i}: {escape(dev['name'])} ({dev['max_input_channels']} ch)" + (f"  [dim]{kind}[/dim]" if kind else ""))


def _existing_library(library: Path | None, settings: config.Config) -> Library:
    """The library, for commands that only read it: a mistyped --library mustn't create a folder."""
    songs = Library(library or Path(settings.library))
    if not songs.root.is_dir():
        console.print(f"There's no library at {escape(str(songs.root))}. Check --library or ZONG_DIR, "
                      "or run `zong init`.")
        raise typer.Exit(1)
    return songs


def _song_named(songs: Library, name: str) -> str | None:
    """The song called `name`, or the only one whose name contains it."""
    partial = [song for song in songs.songs() if name.casefold() in song.casefold()]
    return songs.find_song(name) or (partial[0] if len(partial) == 1 else None)


def _find_song(songs: Library, name: str) -> str:
    """The song called `name`, or the only one whose name contains it; stops if there's none."""
    partial = [song for song in songs.songs() if name.casefold() in song.casefold()]
    song = _song_named(songs, name)
    if song is None:
        hint = f"; did you mean {' or '.join(partial)}?" if partial else f" in {songs.root}"
        console.print(f"No song called “{escape(name)}”{escape(hint)}")
        raise typer.Exit(1)
    return song


def _take_report(rated: Rated, earlier: list[Rated], marks: zong_core.Marks,
                 original: lib.Original | None) -> None:
    """A take's rating, then its pitch in detail and what stands out against the song's original: what
    `zong rec` and `zong add` say once a take is filed, and what `zong progress --take` shows."""
    overall, details, compared = feedback.rating_parts(rated, earlier, marks, pitch_figures=False)
    if overall is None:
        console.print(f"[dim]{feedback.UNRATED}[/dim]")
        return
    compared = f"[green]{compared}[/green]" if compared == feedback.BEST_YET else compared
    console.print(" · ".join([f"Rated [bold]{overall:.1f}/10[/bold]", *details, *([compared] if compared else [])]))
    if comparison := rated.comparison:
        best, worst = marks.melody_best_cents, marks.melody_worst_cents
        under, over = sum(line.cents < 0 for line in comparison.lines), sum(line.cents > 0 for line in comparison.lines)
        console.print(f"Pitch, against the melody ({len(comparison.lines)} lines compared):")
        console.print(f"  Typically {comparison.typical:.0f}¢ off, either way (10/10 at {best:g}¢, 0/10 at {worst:g}¢)")
        console.print(f"  Typically {feedback.lean(comparison.lean)}: {under} line{'' if under == 1 else 's'} sit"
                      f"{'s' if under == 1 else ''} under the melody, {over} over")
        _melody_feedback(comparison, sitting=False)
    elif rated.metrics.pitch_cents is not None:
        best, worst = marks.pitch_best_cents, marks.pitch_worst_cents
        on_the_scale = feedback.ON_THE_SCALE.lower().rstrip(".")
        console.print("Pitch, against the song's scale" + (f" [dim]({on_the_scale})[/dim]:" if original else ":"))
        console.print(f"  Typically {rated.metrics.pitch_cents:.0f}¢ off, either way "
                      f"(10/10 at {best:g}¢, 0/10 at {worst:g}¢)")
        if (lean := rated.metrics.pitch_lean_cents) is not None:
            console.print(f"  Typically {feedback.lean(lean)}, against your instrument's tuning")
        else:
            console.print("  [dim]Where the notes sit, under or over, wasn't measured for this take.[/dim]")


def _melody_feedback(comparison: melody.Comparison, sitting: bool = True) -> None:
    """feedback.melody_points(), with when the lines furthest from the melody and closest to it start in the take.
    Without `sitting`, where the lines sit is left out (it's been said)."""
    transposed, sits, far, close = feedback.melody_points(comparison)
    sits = sits if sitting else None
    if transposed:
        console.print(f"[dim]{transposed}[/dim]")
    if sits:
        console.print(sits)
    if not far and not sits:
        console.print(feedback.ALL_CLOSE)
    for heading, lines in (("Furthest from the melody:", far), ("Closest to the melody:", close)):
        if lines:
            console.print(heading)
        for line in lines:
            console.print(f"  {feedback.clock(line.start)}  “{escape(_shorten(line.text))}”  {feedback.off(line)}")


def _shorten(text: str, width: int = 40) -> str:
    return text if len(text) <= width else text[:width - 1].rstrip() + "…"


def _sparkline(values: list[float]) -> str:
    return "".join("▁▂▃▄▅▆▇█"[min(7, int(v / 10 * 8))] for v in values)


def _check_models() -> None:
    try:
        models.check()
    except models.NotDownloaded as e:
        _stop_without_models(e)


def _stop_without_models(missing: models.NotDownloaded) -> NoReturn:
    console.print(f"[yellow]{missing} Run `zong init` to download.[/yellow]")
    raise typer.Exit(1)


def _rate(songs: Library, takes: list[Take], with_melody: bool = False) -> list[Take]:
    try:
        return feedback.rate(songs, takes, terminal, with_melody)
    except models.NotDownloaded as e:
        _stop_without_models(e)


def _rate_all(songs: Library, song: str) -> tuple[list[Take], list[Rated | None], lib.Original | None]:
    try:
        return feedback.rate_all(songs, song, terminal)
    except models.NotDownloaded as e:
        _stop_without_models(e)


def _settings() -> config.Config:
    """Saved settings, after checking setup is done (so a take is never recorded for nothing)."""
    if not config.exists():
        console.print("[yellow]Run `zong init` first to choose your folder and microphone.[/yellow]")
        raise typer.Exit(1)
    _check_models()
    settings = config.load()
    settings.genius_token = os.environ.get("GENIUS_ACCESS_TOKEN") or settings.genius_token
    if settings.take_format not in lib.FORMATS:
        console.print(f"[yellow]take_format in {escape(lib.tilde(config.PATH))} must be {' or '.join(lib.FORMATS)}. "
                      "Run `zong init` to choose again.[/yellow]")
        raise typer.Exit(1)
    return settings


def _pick_device(current: str | None) -> str | None:
    import sounddevice as sd

    names = [d["name"] for d in sd.query_devices() if d["max_input_channels"] > 0]
    if not names:
        console.print("[yellow]No microphone found; plug one in and run `zong init` again.[/yellow]")
        return current
    connections = microphones.connections()
    system_default = sd.default.device[0]
    suggested = microphones.suggest(names, connections, current,
                                    sd.query_devices(system_default)["name"] if system_default >= 0 else None)
    notes = [microphones.describe(connections.get(name, "")) for name in names]
    if _interactive():
        return names[widgets.pick(console, names, names.index(suggested), notes)]
    for i, (name, note) in enumerate(zip(names, notes), 1):
        console.print(f"  {i}. {escape(name)}" + (f"  [dim]{note}[/dim]" if note else ""))
    number = IntPrompt.ask("Number", choices=[str(i) for i in range(1, len(names) + 1)],
                           default=names.index(suggested) + 1, show_choices=False)
    return names[number - 1]


def _offer_move(old: Path, new: Path) -> None:
    """When the library changes folder, offer to move what's in the old one: left there, Zong no longer sees
    it. Everything goes, hidden files too (each song's original, takes waiting to be filed)."""
    if not old.is_dir() or old.resolve() == new.resolve():
        return
    if not lib.contents(old):
        return
    if new.resolve().is_relative_to(old.resolve()):
        console.print(f"[yellow]{escape(lib.tilde(new))} is inside your library, so your recordings stay in "
                      f"{escape(lib.tilde(old))}. Move them in Finder if you want them there.[/yellow]")
        return
    if clashes := lib.clashes(old, new):
        console.print(f"[yellow]{escape(lib.tilde(new))} already has {escape(', '.join(clashes))}, so your recordings "
                      f"stay in {escape(lib.tilde(old))}. Merge the two folders in Finder.[/yellow]")
        return
    console.print(f"Your recordings are in {escape(lib.tilde(old))}. Left there, Zong won't see them.")
    if _interactive():
        move = widgets.pick(console, [f"Move them to {lib.tilde(new)}", f"Leave them in {lib.tilde(old)}"]) == 0
    else:
        move = Confirm.ask(f"Move them to {escape(lib.tilde(new))}?", default=True)
    if not move:
        return
    try:
        with console.status("Moving your recordings…"):
            lib.move(old, new)
    except OSError as e:
        console.print(f"[red]Couldn't move everything: {escape(str(e))}[/red] What moved is in {escape(lib.tilde(new))}, "
                      f"the rest still in {escape(lib.tilde(old))}. Nothing was saved: finish in Finder, then run "
                      "zong init again.")
        raise typer.Exit(1) from None
    console.print(f"[green]✓[/green] Moved your recordings to {escape(lib.tilde(new))}")


def _pick_format(current: str) -> str:
    """How takes are saved. Takes already filed stay as they are."""
    labels = {"mp3": "MP3", "m4a": "Apple Lossless (.m4a)"}
    notes = {"mp3": "about 1.4 MB a minute", "m4a": "exactly as recorded, about 4 times larger"}
    current = current if current in lib.FORMATS else lib.FORMATS[0]
    console.print("Save each take as:")
    if _interactive():
        return lib.FORMATS[widgets.pick(console, [labels[f] for f in lib.FORMATS], lib.FORMATS.index(current),
                                        [notes[f] for f in lib.FORMATS])]
    for f in lib.FORMATS:
        console.print(f"  {f}: {labels[f]}, {notes[f]}")
    return Prompt.ask("Format", choices=list(lib.FORMATS), default=current)


def _ask_token(current: str | None) -> str | None:
    while True:
        token = Prompt.ask("Token" + (" (Enter keeps the saved one)" if current else " (Enter to skip)"),
                           password=True, default=current or "", show_default=False).strip()
        if not token:
            return None
        try:
            with console.status("Checking the token with Genius…"):
                genius.search("hello", token)
        except genius.InvalidToken:
            console.print("[yellow]Genius rejected that token. Paste it again, or press Enter to skip.[/yellow]")
            current = None
            continue
        except genius.GeniusError as e:
            console.print(f"[yellow]{escape(str(e))}; saving the token anyway.[/yellow]")
            return token
        console.print("[green]✓[/green] Token works.")
        return token


def _interactive() -> bool:
    """A real terminal, where arrow-key prompts work (not piped input, nor tests)."""
    return sys.stdin.isatty() and console.is_terminal


def _slide_marks(settings: config.Config) -> None:
    def marked(**chosen: float) -> zong_core.Marks:
        return zong_core.Marks(**{**vars(rating.DEFAULTS), **chosen})

    def examples(values: list[float], fmt: str, marks: zong_core.Marks, key: str) -> str:
        measure = (lambda v: rating.Metrics(v, None)) if key == "pitch" else (lambda v: rating.Metrics(None, v / 100))
        return "  ·  ".join(f"{fmt.format(v)} → {rating.scores(measure(v), marks)[key]:.1f}" for v in values)

    def pitch(best: float, worst: float) -> str:
        return "A take " + examples([15, 20, 25, 30], "{:g}¢ off", marked(pitch_best_cents=best, pitch_worst_cents=worst), "pitch")

    def on_melody(best: float, worst: float) -> str:
        marks = marked(melody_best_cents=best, melody_worst_cents=worst)
        return "A take " + "  ·  ".join(f"{v:g}¢ off → {_melody_score(v, marks):.1f}" for v in (20, 40, 60, 80))

    def timing(best: float, worst: float) -> str:
        return "A take " + examples([1.5, 2.5, 4, 5], "±{:g}%", marked(timing_best_percent=best, timing_worst_percent=worst),
                                    "timing")

    cents, percent = "{:g}¢".format, "±{:g}%".format
    s = settings
    s.pitch_best_cents = widgets.slide(console, "  Pitch scores 10/10 within", s.pitch_best_cents, 0,
                                       s.pitch_worst_cents - 1, 1, cents, lambda v: pitch(v, s.pitch_worst_cents))
    s.pitch_worst_cents = widgets.slide(console, "  Pitch scores 0/10 from", s.pitch_worst_cents, s.pitch_best_cents + 1,
                                        50, 1, cents, lambda v: pitch(s.pitch_best_cents, v))
    s.melody_best_cents = widgets.slide(console, "  Against the original's melody, pitch scores 10/10 within",
                                        s.melody_best_cents, 0, s.melody_worst_cents - 5, 1, cents,
                                        lambda v: on_melody(v, s.melody_worst_cents))
    s.melody_worst_cents = widgets.slide(console, "  Against the original's melody, pitch scores 0/10 from",
                                         s.melody_worst_cents, s.melody_best_cents + 5, MELODY_LIMIT, 5, cents,
                                         lambda v: on_melody(s.melody_best_cents, v))
    s.timing_best_percent = widgets.slide(console, "  Timing scores 10/10 within", s.timing_best_percent, 0,
                                          s.timing_worst_percent - 0.5, 0.5, percent,
                                          lambda v: timing(v, s.timing_worst_percent))
    s.timing_worst_percent = widgets.slide(console, "  Timing scores 0/10 from", s.timing_worst_percent,
                                           s.timing_best_percent + 0.5, 15, 0.5, percent,
                                           lambda v: timing(s.timing_best_percent, v))
    s.pitch_weight_percent = widgets.slide(console, "  The rating is", s.pitch_weight_percent, 0, 100, 5, _shares,
                                           lambda v: f"A take with pitch 8.0 and timing 5.0 → {(8 * v + 5 * (100 - v)) / 100:.1f}")


def _shares(pitch_percent: float) -> str:
    return f"{pitch_percent:g}% pitch, {100 - pitch_percent:g}% timing"


def _ask_share(current: float) -> float:
    while True:
        share = FloatPrompt.ask(f"Pitch's share of the rating, in % (timing gets the rest) ({current:g})",
                                default=float(current), show_default=False)
        if 0 <= share <= 100:
            return share
        console.print("[yellow]Between 0 and 100.[/yellow]")


def _ask_range(label: str, best: float, worst: float, limit: float | None = None) -> tuple[float, float]:
    """Ask for the value scoring 10 and the one scoring 0 until they make sense."""
    console.print(label)
    while True:
        new_best = FloatPrompt.ask(f"  Scores 10 at or below ({best:g})", default=float(best), show_default=False)
        new_worst = FloatPrompt.ask(f"  Scores 0 at or above ({worst:g})", default=float(worst), show_default=False)
        if 0 <= new_best < new_worst and (limit is None or new_worst <= limit):
            return new_best, new_worst
        console.print("[yellow]The 10/10 value must be below the 0/10 value" +
                      (f", and at most {limit:g}." if limit else ".") + "[/yellow]")


def _summarize(tally: Counter[str], dry_run: bool) -> None:
    skipped = {reason: n for reason, n in tally.most_common() if reason not in ("filed", "unreadable")}
    parts = [f"{'Would file' if dry_run else 'Filed'} {tally['filed']} take{'' if tally['filed'] == 1 else 's'}"]
    if skipped:
        parts.append(f"skipped {sum(skipped.values())}: " + ", ".join(f"{reason} ({n})" for reason, n in skipped.items()))
    if tally["unreadable"]:
        parts.append(f"couldn't read {tally['unreadable']}")
    console.rule()
    console.print(" · ".join(parts))


def _file_take(src: Path, recorded: datetime, songs: Library, language: str | None, isolate_voice: bool,
               genius_token: str | None, from_mic: bool) -> Path | None:
    """File one take, asking which song it is when that isn't clear. Returns where it was saved, or None
    if it wasn't kept (silent, or too short)."""
    heard = filing.listen(src, recorded, songs, language, isolate_voice, terminal,
                          keep=_worth_keeping if from_mic else None)
    if heard is None:
        return None
    try:
        choice, ranked, candidates = filing.recognize(heard.lines, songs, genius_token, terminal)
        choice = choice or _ask(ranked, candidates[0] if candidates else None, songs)
        return filing.save(heard, choice, songs, terminal).path
    finally:
        heard.take.unlink(missing_ok=True)  # if it wasn't filed


def _worth_keeping(samples: np.ndarray, start: float, end: float) -> bool:
    """Whether a take just recorded is kept: not if it's silent, and if it's short, only if you say so."""
    if filing.silent(samples):
        console.print("[yellow]The recording is completely silent, so it wasn't kept. Allow your terminal app to "
                      "use the microphone in System Settings → Privacy & Security → Microphone.[/yellow]")
        return False
    playing = filing.playing_seconds(samples, start, end)
    if playing < filing.MIN_TAKE_SECONDS and not Confirm.ask(f"Only {playing:.0f}s of playing. Keep this take?", default=False):
        console.print("Discarded.")
        return False
    return True


def _ask(ranked: list[tuple[str, float]], suggestion: genius.Candidate | None, songs: Library,
         can_skip: bool = False) -> Choice | None:
    """Which song this is, as you answer. None when `can_skip` and you skip it."""
    options = filing.song_options(ranked, suggestion, songs)
    console.print("[bold]Which song is this?[/bold]")
    if _interactive():
        return _pick_song(options, songs, can_skip)
    for i, (_, name, where) in enumerate(options, 1):
        console.print(f"  {i}. {escape(name)} [dim]({where})[/dim]")
    answer = _input("Number, song name (Tab completes), " + ("Enter for Unsorted, or - to skip it: " if can_skip
                                                            else "or Enter for Unsorted: "), list(songs.songs()))
    if can_skip and answer == "-":
        return None
    if answer.isdigit() and 1 <= int(answer) <= len(options):
        return options[int(answer) - 1][0]
    return filing.choice_named(answer, songs)


def _pick_song(options: list[tuple[Choice, str, str]], songs: Library, can_skip: bool) -> Choice | None:
    """_ask()'s question, answered with the arrow keys."""
    labels = [name for _, name, _ in options] + ["Another song…", lib.UNSORTED] + (["Skip it"] if can_skip else [])
    notes = [where for _, _, where in options] + ["type its name (Tab completes)", "", "and don't ask again"]
    while True:
        chosen = widgets.pick(console, labels, 0, notes[:len(labels)])
        if chosen < len(options):
            return options[chosen][0]
        if chosen == len(options):  # another song
            if name := _input("Song name (Enter to go back): ", list(songs.songs())):
                return filing.choice_named(name, songs)
            continue
        return Choice(None) if chosen == len(options) + 1 else None  # Unsorted, or skipped


def _input(prompt: str, completions: list[str]) -> str:
    """Read a line, with Tab completing your song names."""
    try:
        import readline
    except ImportError:
        readline = None
    if readline:
        def complete(text: str, state: int) -> str | None:
            matches = [c for c in completions if c.casefold().startswith(text.casefold())]
            return matches[state] if state < len(matches) else None

        readline.set_completer_delims("")
        readline.set_completer(complete)
        readline.parse_and_bind("bind ^I rl_complete" if "libedit" in (readline.__doc__ or "") else "tab: complete")
    try:
        return input(prompt).strip()
    except EOFError:
        return ""
    finally:
        if readline:
            readline.set_completer(None)


def _when(path: Path) -> str:
    return escape(feedback.when(path))


def _length(path: Path) -> str:
    try:
        minutes, seconds = divmod(round(mutagen.File(path).info.length), 60)
    except Exception:
        return "?"
    return f"{minutes}:{seconds:02d}"
