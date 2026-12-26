# Zong

Record your covers from the terminal, singing along to a guitar, a piano or any other
instrument. Zong works out which song you played, files each take as
`<Song>/<date>_<time>.mp3` and rates it, so you can hear and see how every song evolves.

```
$ zong rec
● REC 03:12  ██████████████░░░░░░░░░░░░░░░░  press any key to stop
Heard: “…”
Recognized Harbor Lights from your earlier takes.
✓ Saved Harbor Lights/2026-09-21_18-30.mp3 (take 7 of 7)
Rated 7.5/10 · pitch 7.3/10 · timing 7.8/10 (tempo ±2.1%) · your best: 7.9
Pitch, against the song's scale:
  Typically 21¢ off, either way (10/10 at 12¢, 0/10 at 38¢)
  Typically 8¢ under, against your instrument's tuning
```

## How it recognizes a song

1. **Demucs separates your voice from the instrument.** Whisper is trained on speech and
   loses the words under a loud accompaniment. On test takes with a guitar 6 dB louder
   than the voice, it caught 48% of the words from the raw mix and 98% from the separated
   voice. It takes about 4 s per minute of recording on the GPU. Skip it with
   `--no-isolate`; the take is then rated later, when `progress` or `play --rating` needs it.
2. **Whisper transcribes the lyrics** of the whole take, with when each word is sung (for rating
   against the original's melody, below).
3. **Your earlier takes:** if the lyrics clearly match a song you've already recorded,
   the take is filed there.
4. **Genius:** for a song you haven't recorded before, a few lyric lines are searched on
   Genius. If the same song comes up first more than once, it's filed under that title. Covers of a song
   share its title, and Genius often lists one first: when Genius links what it found to an original of the
   same title (a cover, or a live version), the take is filed as the original artist's song.
5. **You:** otherwise you pick one of the best guesses with the arrow keys, or another song, whose
   name you type (Tab completes your song names), or leave the take in `Unsorted/`.

Everything runs on your Mac. Only step 4 goes online, and it sends only a few lyric
lines, then the Genius id of the song they found, to ask whether it's a cover. The only other times Zong
goes online are when you ask it to find a song's original on YouTube
(see [Rating against the original melody](#rating-against-the-original-melody)), or to get a tab from Songsterr.
The desktop app also asks GitHub whether there's a newer version when it opens, and keeps the yt-dlp it installs up to
date from PyPI.

## The desktop app

Zong is also a Mac app. It records takes, files them and shows how they rated; its other tabs are your library
(each song's takes to play, how they've gone over time, and line by line, singing along, and replaying a take over the
melody), a tuner, and the settings. It needs a Mac with Apple Silicon and macOS 14, but neither Homebrew nor a
terminal. Download the `.dmg` from the [latest release](https://github.com/lafarguem/zong/releases/latest) and
drag Zong into Applications.

- **The first time, macOS refuses to open it,** as it isn't signed with a paid Apple account. Allow it in System
  Settings → Privacy & Security → Open Anyway. macOS may ask for the microphone again after an update.
- **The first launch installs what it needs** (about 3 GB with the models), in
  `~/Library/Application Support/io.github.lafarguem.zong`. It shares its settings, library and models with
  `zong`, if you use both.
- **Recordings you already have** are added from the Library, or dropped onto the window: files, or a folder to pick
  the songs out of. The originals are left where they are.
- **Add… → Song from YouTube**, above your songs, is for one you haven't recorded yet: type its name, pick the original among the
  videos YouTube finds, and it's ready to sing along to. Your first take of it is then recognized by the original's
  lyrics.
- **A song's original** has a page of its own, opened from the song's: found on YouTube, or a recording of yours, with
  a tab from Songsterr or a Guitar Pro file, and which of its tracks to sing along to. **Add… → Originals for several
  songs** does them in one go. The first time, it installs yt-dlp for that (about 110 MB), which it then keeps
  up to date by itself.
- **Find a song,** above every list of songs, narrows it as you type, whatever the case and accents.
- **Recording, singing along and tuning each have their own microphone,** picked there and kept for the next time. While
  the one picked isn't connected, the Mac's usual one stands in for it. Singing along, your pitch can be read from one
  microphone and the take recorded with another: **Pitch** and **Record**, under the song.
- **Your phone** pairs with the Mac by the QR code in the Phone tab, once it's turned on: scan it from the Zong app's
  Settings. Without the app, scan it with the camera: it opens the page `zong serve` puts up, to record from the browser
  (see [Recording from your phone](#recording-from-your-phone)). It's then up whenever the app is open.
- **It opens with a zong.** A click skips it, and Settings turns the sound off.
- **When a newer version is out,** it says so, and opens the page to download it from.

## Setup

Needs a Mac with Apple Silicon.

```sh
brew install lafarguem/tap/zong
zong init
```

It used to be called Woodshed (its command was `shed`), then Sortasing (`sorta`): `brew update && brew upgrade` brings
the new name. Your settings are moved to `~/.config/zong` the first time, and your library stays in the folder it's in.

`zong init` asks four things, then downloads the models (about 1.9 GB, once). Pick with the
arrow keys. Every question has a default, so pressing Enter all the way through works:

1. **Where to save recordings, and how.** Default: `~/Music/Zong`, as MP3 (about 1.4 MB a minute).
   Apple Lossless (`.m4a`) keeps takes exactly as recorded, in files about 4 times larger. Changing it
   only affects the takes filed from then on, and `zong rec --m4a` (or `--mp3`) decides for one take.
   Picking another folder offers to move your recordings there, unless it already has a song of the same name.
2. **Which microphone,** from a list that shows how each is connected. It suggests an audio
   interface if you have one, else your Mac's built-in mic. Bluetooth earbuds record at
   phone-call quality.
3. **A Genius access token** (optional) to recognize new songs. Create a free API client
   at https://genius.com/api-clients and click "Generate Access Token". The token is
   checked before it's saved.
4. **How takes are rated** (optional): sliders for the reference points below (for pitch against the
   song's scale, and against the original's melody; for timing), and for how much pitch and timing each count
   in the rating, with a live preview of what example takes would score.
   Changing them re-scores every take instantly.

Answers go to `~/.config/zong/config.toml`, which only you can read. Run
`zong init` again anytime to change them.

## Usage

```sh
zong rec                    # record until you press a key
zong rec --auto-stop 8      # …or until 8 s of silence
zong rec --m4a              # save this take as Apple Lossless (or --mp3), whatever `zong init` chose
zong rec --later            # only record, to record the next take right away…
zong add                    # …then file every take recorded that way
zong serve                  # record from your phone: open the page it shows (see below)
zong add ~/Downloads/*.m4a  # file recordings you already have (voice memos: the date is kept)
zong add ~/Downloads/Memos  # …or a whole folder: it picks out the songs (see below)
zong songs                  # every song, with take counts and dates
zong songs harbor           # the takes of one song
zong play harbor            # its first take, then its latest (any key skips)
zong progress harbor        # every take's rating, first to latest
zong progress harbor -t 3   # take 3 in detail: its rating, and its best and worst lines against the melody
zong progress harbor --lines  # each line of the song across your latest takes, against its melody
zong play harbor --rating   # your worst take, then your best (or --pitch, --timing: on that alone)
zong play harbor -t 3       # take 3 (--take 3)
zong replay harbor          # your latest take over its song's melody, on a page: what you sang, as when singing along
zong replay harbor -t 3     # …or take 3 (see Replaying a take)
zong original ~/Music/harbor-lights.mp3  # rate a song's pitch against the original's melody
zong original harbor       # …or find the original on YouTube (needs yt-dlp, see below)
zong original harbor --songsterr  # sing along to the notes of Songsterr's tab of it (see Singing along)
zong original harbor --tab ~/Downloads/harbor.gp  # …or of a Guitar Pro file
zong original --new 'Harbor Lights'  # add a song before recording it: pick its original on YouTube
zong original --batch       # every song without an original: its recording from YouTube, its tab from Songsterr
zong original --batch harbor 'night river'  # …or the songs named, one argument each
zong serve                  # …and sing along to the original on the page's Sing tab, your pitch drawn over its melody
                            # …or replay any take on its Replay tab, as `zong replay` does
zong tune                   # tune your guitar: pluck a string, see which way to turn it
zong tune drop d            # …in another tuning (see Tuning your guitar)
zong devices                # microphones you can record from, and how they're connected
zong init                   # change the folder, format, microphone, token or how takes are rated
```

Flags and environment variables override what `zong init` saved:

| Setting | Flag | Environment variable |
|---|---|---|
| Library folder | `--library` | `ZONG_DIR` |
| Input device | `--device` | `ZONG_DEVICE` |
| Singing language (detected if unset) | `--language` | `ZONG_LANGUAGE` |
| Genius token | | `GENIUS_ACCESS_TOKEN` |
| Whisper model (run `zong init` after changing it) | | `ZONG_WHISPER_MODEL` |

### Recording several takes in a row

Filing a take takes about a minute (separating the voice, transcribing the lyrics, rating it). To keep
playing instead, record with `zong rec --later`: the take is kept as soon as you stop, and you can
record the next one. `zong add` then files them all, oldest first, and asks about the songs it isn't sure
of at the end, once it has filed the rest (naming one often makes the others clear). A silent take is
still caught as soon as you stop, so a microphone that isn't allowed doesn't cost you a session.

### Recording from your phone

Run `zong serve` on the Mac, and open the page it shows on your phone, on the same Wi-Fi: scan its QR code,
or type the link. Record there: each take is sent to the Mac as soon as you stop, and filed there. The page
then shows how it went: the song, its rating, and the lines furthest from the melody and closest to it if the
song has an original. When the song isn't clear, the page asks you which it is. Takes are filed one at a time, in the
order they arrive, so naming the first take of a new song lets the next ones be recognized.

- `zong serve --later` only receives the takes: they wait to be filed by `zong add`, as `zong rec --later`
  takes do.
- The page's Library tab shows your songs, how each one's takes rated, and plays them.
- The page's Sing tab plays a song's original in your headphones, and draws your pitch over its
  melody as you sing along (see Singing along).
- The page's Replay tab plays one of your takes with what you sang drawn over its song's melody, as `zong replay`
  does (see Replaying a take).
- Swiping back leaves the song or the take you opened, rather than the page. On its side, the phone shows the melody wider.
- The page's Tune tab tunes your guitar, as `zong tune` does (see Tuning your guitar), from the phone's microphone.
- When the phone has more than one microphone (a headset's, an audio interface's), a list on those tabs picks
  the one to listen to (while singing, under Sound). Record, Sing and Tune each have their own, which the page remembers. Picked while singing or tuning, it's listened
  to at once; while recording, from the next take.
- Ctrl+C stops it, and the page on your phone closes (or, where the browser won't let a page close itself, says
  it can be closed, and stops listening). A take being filed is finished first; one whose song you haven't said yet waits for
  `zong add`, as does any take that couldn't be filed.
- The page records music as it sounds: without the noise suppression, echo cancellation and automatic volume
  that phones apply to calls.
- Phone browsers only let a page use the microphone over HTTPS, so the page has a certificate of Zong's
  own. Your phone warns that it doesn't know it: go on anyway (Advanced, then Proceed). If macOS asks
  whether to accept incoming connections, allow them.
- The link carries a secret, so nobody else on the network can send you takes. It stays the same, so you can
  bookmark it (unless your Mac's address on the network changes).
- The screen stays on while you record, since a phone that goes to sleep can stop the recording. A take that
  couldn't be sent stays on the phone, even if the page is closed, and is sent once the Mac answers (with the page
  open); or save it on the phone.
- Add the page to your home screen (Share, or the browser's menu) to open it like an app. The link is the same each time,
  as long as the Mac's address is; the one ending in .local, in the app's Phone tab, doesn't depend on it.

### Adding a backlog

Give `zong add` a folder of old recordings, and it files the songs in it:

1. **A quick check for singing** comes first, about a second per minute of recording. Recordings
   without singing (talking, an instrument alone), and those shorter than 20 s, are skipped, before
   anything is transcribed or sent to Genius. Hidden files, like a recorder app's recently deleted
   recordings, are left out.
2. **The songs are recognized as usual,** oldest first, so each take filed helps recognize the later
   ones.
3. **The ones it can't name are kept for the end,** one question each. There, you can also skip a
   recording: it isn't filed, nor asked about again.

Run `zong add --dry-run <folder>` first to see what it would file and skip. Recordings already filed
or skipped are remembered, so adding the folder again only looks at the new ones. A file named on
its own (`zong add memo.m4a`) is always filed.

## How takes are rated

Each take gets a rating out of 10 when it's filed. It's 60% pitch and 40% timing unless you
choose otherwise in `zong init`, and it runs locally in a few seconds. Takes filed before rating existed, or rated by an earlier version
of the measurements, get rated the first time `progress` or `play --rating` needs them.

| | What's measured | 10/10 at | 0/10 at |
|---|---|---|---|
| **Pitch** | How far your held notes typically are from the nearest note of the song's scale, in cents (1/100 of a semitone), compared with your instrument's tuning. Singing along with an instrument tuned a bit sharp isn't penalized. | 12¢ | 38¢ (random notes) |
| **Timing** | How much your tempo wanders across the song, followed through the instrument's attacks (strums, piano chords). For sustained sounds with hardly any attacks (organ, pads, bowed strings), it follows when the chords change instead. | ±1% | ±6% |

**How it works:** [RMVPE](https://arxiv.org/abs/2306.15412), a pitch model built for singing
voices, reads your voice straight from the recording. Demucs separates the instrument to find
its tuning and tempo.
- Notes are measured against the scale your singing fits best (major, or its relative minor),
  not against all 12 notes. Against all 12, a note more than 50¢ off would count as nearer the
  next one, so random notes would read 25¢ and nothing could read worse. Against the scale's 7,
  errors up to 100¢ show, and random notes land around 38¢.
- The typical (median) note is what counts, so the odd misheard note, or one outside the scale,
  counts for little.
- The tempo is followed within ±13% of the song's own: searched wider, a steady beat gets misread
  now and then as 3/4 or 4/3 of itself. Stretches where the beat isn't found are left out.

**How accurate it is:**
- Professional recordings (a studio recording and two acoustic covers) score 8.7 to 9.9. A
  loose, stripped-back performance scores 5.4, on its timing.
- On synthetic takes with known flaws, pitch reads within 2-3¢ of the truth, even with vibrato,
  scoops into notes and falls off them. A singer 20¢ off on every note scores about 6.8 on pitch.
- On a professional voice, RMVPE and an unrelated pitch tracker (YIN) agree within 1¢.
- On synthetic takes, rushing 12% over a song costs about 5 points of timing, on guitar or organ
  alike, and strums off by up to ±40 ms about 4.5. A perfectly steady player scores 10.

**What it can't tell:**
- stops and restarts
- the timing of individual notes or strums
- timing when you sing a cappella (pitch then measures how consistent your notes are with
  each other)
- whether you sang the right melody (a wrong note sung in tune counts as in tune), unless the song
  has an original (see below)
- tone and expression

`zong progress` shows two figures for pitch: how far off your notes typically are, either way, which is
what's rated, and where they typically sit, under or over. `zong progress --take` spells both out for one
take, and so do `zong rec` and `zong add` once a take is filed. A take whose notes stray both ways and one
sung flat throughout can be just as far off, but only the second leans. Against the scale, takes rated
before Zong measured the second only have the first; against the original's melody, both are always there.

The reference points are judgment calls, set so that professional recordings score about 9. Change
them with `zong init` (or the `pitch_*`, `melody_*` and `timing_*` keys in `config.toml`), along with pitch's
share of the rating (`pitch_weight_percent`). Scores are recomputed from each take's saved
measurements, so nothing gets re-analyzed.

### Rating against the original melody

The scale can't tell a wrong note sung in tune from the right one, nor a take sung a semitone under
your guitar from one in key. Give a song an original to follow, and its pitch is
rated against that melody instead:

```
$ zong original ~/Music/harbor-lights.mp3
It sounds like “Harbor Lights”. Rate that song against it? [y/n] (y):
✓ “Harbor Lights” is now rated against the melody of harbor-lights.mp3 (38 lines heard).
$ zong rec
…
✓ Saved Harbor Lights/2026-09-22_18-30.mp3 (take 8 of 8)
Rated 6.1/10 · pitch 5.0/10 · timing 7.8/10 (tempo ±2.1%) · your best: 6.4
Pitch, against the melody (22 lines compared):
  Typically 58¢ off, either way (10/10 at 15¢, 0/10 at 100¢)
  Typically 40¢ under: 17 lines sit under the melody, 5 over
Furthest from the melody:
  1:12  “and every bell was ringing out your name”  130¢ under
  0:31  “we counted ships until the evening fall”  85¢ over
Closest to the melody:
  0:12  “the lanterns swing above the harbor wall”  4¢ over
```

**How it works:**
1. The original is analyzed like a take: its voice separated, its lyrics transcribed with when each word
   is sung, and the notes held on each word and the chords under it. That's kept in the song's folder
   (`.reference.json`); the recording itself isn't copied.
2. Each line of your take is placed where it fits best among the original's words, misheard, missing and
   extra words allowed, so verses sung in another order, or left out, don't matter.
3. Your instrument's key is read from its chords under the matched words, so a capo or a transposition is
   followed: the melody is moved to your key, and your voice is judged against your instrument. (Sung a
   cappella, the melody moves to the key you sing in.)
4. Each note you hold on a matched word is compared with the note the original sings on it, octaves
   aside, and nothing is capped: a note a semitone off counts as a semitone off. A line's offset is the
   median of its notes', and the rating goes by how far your lines typically are from the melody: 10/10 at
   15¢, 0/10 at 100¢ (a semitone), unless you choose otherwise in `zong init`. Since a line's notes are
   pooled first, a line sung flat throughout costs more than one whose notes stray either way.
5. When most of your lines sit on the same side of the melody, you're told. Up to 3 lines 60¢ or more off
   are pointed out, with when they start in the take, and up to 3 lines within 20¢ of it.

**How accurate it is:** so far, it's been tried on one song: 16 takes by an amateur, and two
professional recordings.
- A professional acoustic cover measured 12¢ from the original (10/10). Still, 3 of its 22 lines read
  60¢ or more off: about 1 line in 7 gets misread even when it's sung right, so a line pointed out is
  worth a listen, not proof.
- The instrument's key was read right on all 16 takes, including two played without the original's capo.
- A take a listener heard sitting a semitone under the guitar measured 123¢ under; one heard in key,
  11¢ over.
- Between 5 and 30 lines of a take get measured, depending on how many words Whisper catches and how many
  notes are held on them. With fewer than 3, the take is rated on the scale.
- A take is analyzed as it's filed (the mp3, not the recording it came from), so analyzing it again reads
  the same. A slightly different copy of the same performance still reads differently, since Whisper can
  catch other words: read from their mp3s rather than their original recordings, takes moved by 8¢
  typically and 38¢ at most (3 points). So a point or two between takes means little.

**Limits:**
- Harmonies, ad-libs and melodies changed on purpose count as off.
- Takes filed before Zong kept melodies (v0.4.0 and earlier) have to be analyzed again, voice
  separated and lyrics transcribed: the first `progress` or `play --rating` after setting an original
  does it, once.

The song is recognized from the recording's lyrics, and you're asked to confirm it. You can also name it
(`zong original harbor ~/Music/harbor-lights.mp3`): if the lyrics don't match your takes of it, you're
told which song they sound like before anything is saved. `zong original harbor` says what a song is rated
against, and `zong original harbor --remove` goes back to the scale.

**Finding the original on YouTube.** If you've installed [yt-dlp](https://github.com/yt-dlp/yt-dlp)
(`brew install yt-dlp`), `zong original harbor` offers to look for the original when the song has none,
and `--search` looks even when it has one. It searches for the artist (when Genius recognized the song)
and the title, lists what it finds (each video's channel, length and the start of its description), and
downloads only the one you pick with the arrow keys: pick the studio version, since a live or acoustic one
has another melody. If the original isn't there, because the song has no artist or the wrong one, pick
"Search again with another artist…" and say who sings the original: it's kept for the song once you pick
one of the videos found. You can also give it a link (`zong original harbor
https://www.youtube.com/watch?v=…`). The download is deleted as soon as its melody has been followed. What's kept is the melody, and the
recording as two mp3s in the song's folder, to sing along to (see Singing along).

**A song you haven't recorded yet.** `zong original --new 'Harbor Lights'` adds it: pick its original among the
videos found (or give a recording or a link), and it's ready to sing along to. Until the song has a take, what you
record is recognized by the lyrics of its original. If you pick none, nothing is added.

**Several songs at once.** `zong original --batch` does this for every song that has no original yet, or
for the songs you name (`zong original --batch harbor 'night river'`, one argument each). You pick each
song's original first, so the questions all come at the start. Then each one is downloaded and followed
in turn, gets its lyrics from Genius and its tab from Songsterr, and nothing more is asked: you can leave it
running. A recording whose lyrics don't match your takes of its song isn't kept. Any song Songsterr has no
tab for is listed at the end, so you can pick one with the bookmark (`zong original harbor --songsterr`).
yt-dlp isn't bundled with Zong because YouTube keeps changing, so it needs updating every few weeks
(`brew upgrade yt-dlp`). Note that YouTube's terms don't allow downloading outside its own apps: whether to
use this is up to you.

### Your lines, take after take

With an original, `zong progress` also follows each line of the song through your latest takes (the last 8
compared with the melody): the lines you're often off, and those you sing closest to it.

```
$ zong progress harbor
…
Line by line, your last 8 takes compared with the melody:
Often off it:
  “and every bell was ringing out your name”  typically 116¢ under · under in 7 of 8 takes
  “we counted ships until the evening fall”  typically 94¢ over · over in 6 of 7 takes
Closest to it:
  “the lanterns swing above the harbor wall”  typically 24¢ off · within 20¢ in 2 of 7 takes
```

`zong progress harbor --lines` shows every line: how far from the melody it's typically sung, either way, and
where, and how each take sang it. A line is said to be often off when it's typically 50¢ or more from the
melody, and on that side in 7 of 10 of the takes that sang it; lines are only judged once 3 takes have sung them.

Each line is compared with the melody moved to where the rest of its take sits. Whole takes move a lot from one
to the next: a take sung a semitone under your guitar is told so as it's filed, and it doesn't put all its lines
off here. On 16 takes of a song by an amateur, which sat anywhere from 274¢ under the melody to 24¢ over:
- How far each line was from the melody itself didn't repeat between halves of the takes (a rank correlation of
  0.08). How far it was from the rest of its take did (0.80, and 0.60 either way).
- Split into halves of 8 (odd and even takes, or the first and last 8), the 3 lines pointed out in each half all
  sat on the same side of the melody in the other half, and 8 of those 12 were pointed out there too.
- A professional cover sang all its lines within 42¢ of the rest of it: none would be pointed out. It sang 3 of
  the lines the amateur was often off, each within 17¢ of the rest: they were the amateur's, not the original's.
- The closest lines are less sure: 6 of the 12 were among the other half's closest, and 1 was even often off
  there. That amateur sang 18% of their lines within 20¢ of where the rest of the take sat; the professional
  cover, 68%.

### Tuning your guitar

`zong tune` is a guitar tuner. Pluck a string, one at a time: it shows which string of the tuning it takes it
for, and how far from its note you are, on a bar from 50¢ flat to 50¢ sharp. The string is green within 5¢,
yellow within 15¢, red further. Nothing is recorded.

```
$ zong tune drop d
Tuner  Drop D

  6 D2   5 A2   4 D3   3 G3   2 B3   1 E4

  ♭ ──────────●─────────┼──────────────────── ♯
  A2  tune up ↑ (25¢ flat)

  Listening to MacBook Pro Microphone  (m: another microphone)
←/→ another tuning · 1-6 only that string · 0 any string · q quits
```

| Tuning | Strings, lowest first |
|---|---|
| Standard | E2 A2 D3 G3 B3 E4 |
| Drop D | D2 A2 D3 G3 B3 E4 |
| Double drop D | D2 A2 D3 G3 B3 D4 |
| DADGAD | D2 A2 D3 G3 A3 D4 |
| Half step down | E♭2 A♭2 D♭3 G♭3 B♭3 E♭4 |
| Whole step down | D2 G2 C3 F3 A3 D4 |
| Drop C | C2 G2 C3 F3 A3 D4 |
| Open D | D2 A2 D3 F♯3 A3 D4 |
| Open E | E2 B2 E3 G♯3 B3 E4 |
| Open G | D2 G2 D3 G3 B3 D4 |
| Open A | E2 A2 E3 A3 C♯4 E4 |
| Open C | C2 G2 C3 G3 C4 E4 |

- Name the tuning to start in (part of its name is enough: `zong tune dadgad`, `zong tune half`), or go from one
  to the next with ←/→. Without a name, it starts in standard tuning.
- The string is the tuning's nearest to what it hears. A new string, or one you're taking to another tuning,
  starts nearer its neighbour: press the string's number (6 is the lowest) to keep to it, and 0 to go back.
- It listens to the microphone `zong init` chose (or `--device`), and says which. Press m to go to the next
  one, e.g. from an audio interface your guitar isn't plugged into to the Mac's own: it goes round them all,
  passing over any it can't listen to. The choice lasts until you quit.
- A reading stays a second after the string has died away, greyed.
- Strummed strings, talk and noise aren't read: it waits for one string ringing alone.
- Notes are counted from A at 440 Hz.
- Away from the Mac, tune from your phone: `zong serve`, then the page's Tune tab. Pick the tuning in its list,
  and tap a string to keep to it.

### Singing along

The Sing tab of `zong serve`'s page plays a song's original, and draws what you sing over its singer's
melody as it scrolls by, as karaoke games do. Put headphones on, so the microphone hears you and your instrument,
not the recording. Nothing is recorded.

- The melody is drawn as a band in every octave, each in its own colour: grey in the octave its singer sings it in,
  violet then purple in those above, teal in the one below (fainter than the singer's). When the melody leaps an
  octave, the colours change rows, so you see it in whichever octave you sing.
  Your notes are drawn at the pitch you sang them, so you see which octave you're in. They're green on the
  melody's note, yellow a semitone off, red further, going by the octave of the melody nearest them: any octave of
  a note counts, and a fifth off is a fifth off in all of them. The picture, 20 semitones tall at most
  so that no more than two of the melody's octaves show, starts on the octave your voice usually
  sits in, in your takes of the song, and slides after your voice when it nears the top or the bottom; drag it up
  or down (or scroll over it) to look elsewhere. Under the picture, the line being sung, the next one, and how much of what you sang was on the
  melody's note.
- Each note is a row of the picture. What you sang stays behind you as blocks, each filling the row of the note you
  were on for as long as you were on it, with a thin line through them: your pitch itself. In the middle of its
  block, the note is in tune; towards its edge, up to half a semitone off. Under the picture, the note you're on
  and how many cents from it you are (from A at 440 Hz), on a small gauge: green within 15¢, yellow within 30¢,
  red further.
- The melody heard in a recording wanders: its singer slides into notes and bends them, and some are misheard.
  With a tab of the song that has its melody, the picture shows the notes the tab writes instead, as blocks (what
  the singer sings stays, as a thin faint line over them), and you're set against those:
  `zong original harbor --songsterr` looks the song up on Songsterr by its name and artist, and downloads its
  tab's tracks from Songsterr's CDN. If Songsterr doesn't answer, has no tab under that name, or none with the
  melody, it opens a page on your Mac that waits for a tab you pick: open the song's
  tab on songsterr.com and click the **To Zong** bookmark (the first time, drag it to your bookmarks bar from
  that page), which reads where the tab is off Songsterr's own page. Or give a Guitar Pro
  file: `zong original harbor --tab ~/Downloads/harbor-lights.gp` (a
  .gp, as Songsterr saves them; the older .gp5 and .gpx aren't read, nor is MIDI). Zong finds which of the tab's
  tracks is the voice, and where its notes fall in the recording, in which key and at what tempo, by laying each
  track over the melody it heard. On 4 songs, the voice's notes fell on the singer's 25 to 40% of the time, and
  they did so far more in one place than anywhere else, which no instrument did, though one followed the voice
  on a synth. (On Space Song, the tab writes the upper of the chorus's two stacked voices, and the lower is
  heard.) Of the tracks that fit, the one on the singer's notes for longest is the voice: a backing voice of a few
  notes may fit as often, but not as long. A backing voice that doubles the voice fits nearly as long (on This
  Fire, 31.4 s against 32.4 s): then the tracks' names say which leads ("Lead Vocals"), and Zong says which
  other track fit nearly as well. `--track backing` (part of a track's name) takes that one instead. On one of the
  songs, the singer's pitch through a written note was within half a semitone of it for 73% of the notes.
  Where the band speeds up and slows down, the notes follow it (2 songs of 9 did, by up to 0.7 and 1.5 s): tabs
  got before Zong did this are laid again when the app or `zong serve` starts.
  `--no-tab` goes back to the melody heard. The tab goes with the original: set another recording,
  and give the tab again. Repeats and alternate endings are followed; a Guitar Pro file with alternate endings or
  jumps (D.S., coda) isn't read.
- The words under the picture are the song's lyrics as Genius writes them, when Genius recognized one of your takes
  of it: each word shown when the same word was heard in the recording, so what Whisper misheard reads right. They're
  fetched from the song's page on genius.com when you set the original (and by `zong serve`, once, for originals
  set before); `zong original harbor` says where they're from. A line misheard all through is shown when the words heard in its place were sung. On 9 songs, 274 of Genius's
  289 lines were timed this way; a line nothing was heard of (a "woah", a backing voice) is left out. Without them (Genius
  out of reach, or its lyrics not those sung in the recording), the words heard in the recording are shown.
  A tab from Songsterr writes the words under the voice's notes (a Guitar Pro file doesn't): Genius's words are
  then shown when their note comes, as that's where its block is, and syllable by syllable where the tab splits
  the word the same way. The words heard still time what the tab doesn't write, and a line whose notes are more
  than a second from where its words were heard (a syllable too many in the tab, and its words slide). A line
  Genius writes more times than the tab's singer sings it is left out. On 2 songs, the notes timed 204 of 242
  and 114 of 118 words; a word's note started 0.15 and 0.3 s after the word was heard, typically. `zong serve`
  gets the words of tabs kept before this, once.
- Two sliders set how loud the band and the singer are: turn the singer down once you know the melody, and both
  once you have the rhythm. The melody keeps scrolling, in time.
- Your notes are drawn about a fifth of a second after you sing them: the pitch tracker needs to hear a little of
  what follows a moment to be sure of it (read as it's sung, it got 29% of the sung moments right; 0.1 s later, 61%).
- It follows your voice over your instrument, which a tuner can't. On 90 s of each of 8 takes, voice and guitar in
  one microphone, it drew 63% of the sung moments plainly at the right note and 2% at a wrong one, and 12% of the
  guitar alone as a voice. A tuner's way of finding the pitch got 23% right, and took the guitar alone for a voice
  a third of the time.
- Where it's less sure the sound is your voice, the dots are faint: with them, 80% of the sung moments are at the
  right note, 8% at a wrong one, and 30% of the guitar alone is drawn. They don't count in the figures under the
  picture.
- The louder your voice against your instrument, the more of it is drawn: 97% of the sung moments with the voice
  10 dB over the instrument, 52% with it up to 10 dB under. Keep the phone near your mouth.
- Nothing is assumed of what you sing: the melody's note isn't used to find yours, so a note far off is drawn where
  it is.
- If your notes are drawn late or early against the melody (Bluetooth headphones are later than the browser
  knows, and turn the microphone to phone-call quality: wired ones are better), the arrows under the sliders move
  them, 20 ms at a time. The phone remembers it.
- It needs the recording, which `zong original` keeps since v0.9, as two mp3s in the song's folder (its singer,
  and the rest: about 5 MB a song). Set the original again if it was set before that.
- The page works on the Mac too: open its link in a browser there.

### Replaying a take

`zong replay harbor` opens a page on your Mac that plays your latest take of a song (`-t 3`: take 3), with the
picture you sing along to: the melody of the song's original scrolls by with its words, and what you sang is drawn
over it, green on the melody's note, yellow a semitone off, red further. It needs an original set since v0.9.

From your phone, the Replay tab of `zong serve`'s page does the same: pick a song, then one of its takes. It's the
same page, with the same picture as the Sing tab. There, the melody is laid along the take when you pick it, which
takes longer than `zong replay` does (about 3 s for each minute of take, against 1): the pitch is read without the
graphics chip, which is kept for filing the takes you record meanwhile. The latest three takes picked are kept
ready. A take filed without its words (`--no-isolate`) is laid by its melody alone there; `zong replay` hears its
words first.

A take has its own time: another tempo, an intro of its own, a solo left out, a chorus sung once more. So the melody
is first laid along the take, each moment of the take given the moment of the original it sings. As nothing is
live, the whole take is there to go by:

1. Its pitch is read with the whole take around each moment (about a second per minute of take), as when it's
   rated, not half a second at a time.
2. The two melodies are laid along each other, 25 moments a second: the take may go up to twice as fast as the
   original, or half as fast.
3. A melody alone doesn't tell the first verse from the second. The words do: where three words in a row were heard
   in your take and are in the song's lines, the take is drawn there. A chorus goes to whichever of its times keeps
   the take going forward.
4. The take may leave the original and pick it up elsewhere (a solo left out, a verse sung again), and the original
   may wait while the take goes on (a longer intro, a break): nothing of the melody is drawn meanwhile.
5. Which of the 12 keys you sing the melody in is found first, by laying the take in each, more coarsely:
   a melody sung far from where it's looked for would be laid anywhere.

- The melody is drawn in your instrument's key (a capo moved, the song transposed), at its tuning, in the octave
  nearest your voice. When your voice is nowhere near it there (a semitone and a half or more away, all through:
  a melody taken a fourth lower than the guitar plays it, say), it's drawn where you sing it, and `zong replay`
  says how far that is.
- When your voice sits a little under or over the melody all through (15¢ or more), `zong replay` says by how much,
  and a box on the page moves the melody there: each line is then seen against the rest of the take.
- Under the picture, a strip shows the whole take, each moment in the colour it's drawn in: click it, or drag along
  it, to go there. Space plays and pauses; ← and → go 5 s back and on. What you're about to sing is drawn too,
  faintly.
- Under the strip: the note you were on and how far from it, the line being sung, and how much of what you sang
  was on the melody's note, over the whole take.
- With a tab, you're set against the notes it writes, as when singing along: where the tab writes another voice
  than the one heard (the upper of Space Song's chorus), you're drawn off it though you sing what its singer does.
  The thin line over the tab's notes is what the singer sings.

**How accurate it is:** so far, it's been tried on 25 takes of 9 songs by one amateur, and looked at on three.
- On a take of Space Song (four choruses sung where the original sings two, then six for eight), each of the 20
  lines came up within a second of where the take's own words were heard.
- 12 of the 25 takes were sung a semitone and a half or more from the melody as their instrument played it, all
  through, 8 of them a fourth or a fifth away. Laid where the voice sings, 38 to 64% of the moments sung in both
  were within half a semitone of the original singer's melody on 10 of them; laid in the instrument's key, 13 to
  41%, with the words a second or two from their notes. So which of the 12 keys you sing in is found before
  anything else.
- Over the 25, 54% of the moments sung in both the take and the original were within half a semitone (19 to 79%).
- A take was followed in 1 to 7 stretches (2.7 on average): each time it leaves the original, or the original
  waits, a new one starts.

**Limits:**
- One key for the whole take: a chorus taken a fourth lower than the verses is drawn off the melody.
- Where the take's guitar plays alone, the odd note of it may be read as your voice, and a melody drawn there.
- An Apple Lossless take is turned into an mp3 for the page (a few seconds), as only Safari plays those.
- `zong replay`'s page is only on your Mac (127.0.0.1), for as long as it runs; from another device, use the
  Replay tab of `zong serve`'s.

## The library is just folders

```
~/Music/Zong/
  Harbor Lights/
    2026-06-02_21-14.mp3
    2026-09-21_18-30.mp3
    .reference.json   (if you gave it one: the melody it's rated against)
    .reference-band.mp3, .reference-voice.mp3   (its recording, to sing along to)
  Unsorted/
```

Each take carries its own transcript, rating and melody in its tags, so you can reorganize in Finder. Move
a misfiled take into the right folder, or rename a folder to rename the song (its original goes with
it), and Zong follows. Raw recordings wait in the hidden `.incoming/` folder until they're filed, so a
crash never loses a take: `zong songs` tells you when some are waiting, and `zong add` files them
(then removes the raw copies).

## Development

Needs [uv](https://docs.astral.sh/uv/), ffmpeg and [Rust](https://rustup.rs) (`brew install uv ffmpeg rust`).

```sh
uv sync
uv run pytest
uv run ruff check src tests
uv run pyright
uv run zong --help
```

What rates a take and recognizes its song, once the models have read it, is in Rust (`core/`), for the Mac and the
Android app alike. `uv` builds it again whenever it has changed; `cargo test --release` in `core/` runs its tests.

`.github/workflows/checks.yml` runs the core's tests, Clippy and rustfmt, and the Android app's tests and build, on what's
pushed to main and on pull requests. The Python tests need a Mac, and GitHub seldom has one free: run them on yours.

## Releasing

From main, on an Apple Silicon Mac, with everything committed: `sh packaging/release.sh 0.25.0`. It sets the version, builds the
Mac app, and runs the Python tests, the linters and the type checks. If they pass, it pushes the version's commit and its
tag, with the app in a draft release. `.github/workflows/release.yml` then runs the other checks, and if they pass,
publishes that release and an updated formula (rendered from `packaging/zong.rb.in`) to
[`lafarguem/homebrew-tap`](https://github.com/lafarguem/homebrew-tap). `gh run watch` follows it, and
`gh workflow run release.yml -f tag=v0.25.0` does it again.

Users then get it with `brew upgrade zong`.

The workflow needs a Personal Access Token with write access to the tap, saved as the
`HOMEBREW_TAP_TOKEN` secret on this repo (the default `GITHUB_TOKEN` can't push to
another repository). Without the secret, the release is still created and the formula
publish is skipped with a warning.

## License

Zong's own code is under the MIT license: see [LICENSE](LICENSE).

- **The Android app as a whole is under the [GPL, version 3](packaging/licenses/GPL-3.0.txt),** as it includes
  [youtubedl-android](https://github.com/JunkFood02/youtubedl-android), which is.
- **The model that tells the voice from the instruments** (Demucs' `htdemucs`, downloaded the first time) has no clear
  license: its author says it's [for scientific purposes only](https://github.com/facebookresearch/demucs/issues/327),
  as [some of what it learned from](https://github.com/adefossez/demucs#license) could only be used for research. Zong is
  free, and doesn't include it. Look into that before using Zong for anything commercial.
- **What each app includes** has its own licenses, which Settings → Licenses shows. `python3 packaging/licenses.py` writes
  them again: run it when the libraries change.
