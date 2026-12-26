//! What Songsterr writes (src/zong/songsterr.py tells how it's laid out).

use super::{Beat, Part, Repeat, Score, Tempo, Track, Unusable, played, unusable};
use crate::lyrics::words;
use regex_lite::Regex;
use serde_json::Value;

const DRUMS: i64 = 1024; // Songsterr's instrument for a drum kit
const MOST_TRACKS: usize = 100;
const MOST_STRINGS: usize = 12;
const LONGEST: usize = 300; // letters of a title
const PAGES: &str = "https://www.songsterr.com/";

/// Where Songsterr keeps a song's tab.
#[derive(Clone, Debug, uniffi::Record)]
pub struct SongsterrSong {
    pub id: i64,
    pub revision: i64,
    pub image: String,
    pub title: String,
    pub artist: String,
    /// Its page.
    pub url: Option<String>,
    pub tracks: Vec<SongsterrTrack>,
}

#[derive(Clone, Debug, uniffi::Record)]
pub struct SongsterrTrack {
    pub part: i64,
    pub name: String,
    /// The MIDI notes of its strings, the highest first.
    pub tuning: Option<Vec<i32>>,
    pub drums: bool,
}

/// Where a tab is kept, as JSON: what the bookmark sent, or, of the song `id`, what Songsterr answered. It's checked: anything can
/// be sent.
#[uniffi::export]
pub fn songsterr_song(sent: &str, id: Option<i64>) -> Result<SongsterrSong, Unusable> {
    let sent: Value = serde_json::from_str(sent).unwrap_or_default();
    let wrong = |what: &str| unusable(format!("what was sent from Songsterr isn't a tab{what}"));
    let text = |value: &Value| value.as_str().unwrap_or_default().trim().chars().take(LONGEST).collect::<String>();
    let number = |value: &Value, lowest: i64, highest: i64| value.as_i64().filter(|n| (lowest..=highest).contains(n));
    if !sent.is_object() {
        return Err(wrong(""));
    }
    // It goes into the addresses its tracks are downloaded from: no "/" nor "..".
    let image = sent["image"].as_str().filter(|image| image.len() <= 100 && matches(r"^[\w-]+(\.[\w-]+)*$", image)).ok_or_else(|| wrong(" (its image)"))?;
    let listed = sent["tracks"].as_array().filter(|tracks| (1..=MOST_TRACKS).contains(&tracks.len())).ok_or_else(|| wrong(" (its tracks)"))?;
    let tracks = listed
        .iter()
        .enumerate()
        .map(|(place, track)| {
            let part = if id.is_some() && track.get("partId").is_none() { Some(place as i64) } else { number(&track["partId"], 0, 1000) };
            Some(SongsterrTrack {
                part: part.filter(|_| track.is_object())?,
                name: text(&track["name"]),
                tuning: strings(&track["tuning"]),
                drums: track["isDrums"] == true || track["instrumentId"] == DRUMS,
            })
        })
        .collect::<Option<_>>()
        .ok_or_else(|| wrong(" (its tracks)"))?;
    let (title, artist) = (text(&sent["title"]), text(&sent["artist"]));
    let url = match id {
        Some(id) => {
            let named = format!("{artist} {title}").to_lowercase();
            let slug: Vec<&str> = named.split(|c: char| !c.is_ascii_alphanumeric()).filter(|part| !part.is_empty()).collect();
            Some(format!("{PAGES}a/wsa/{}-tab-s{id}", slug.join("-")))
        }
        None => Some(text(&sent["url"])).filter(|url| url.starts_with(PAGES)),
    };
    let most = 1 << 53;
    Ok(SongsterrSong {
        id: number(&sent["songId"], 1, most).ok_or_else(|| wrong(" (its song)"))?,
        revision: number(&sent["revisionId"], 1, most).ok_or_else(|| wrong(" (its revision)"))?,
        image: image.into(),
        title: if title.is_empty() { "the song".into() } else { title },
        artist,
        url,
        tracks,
    })
}

fn matches(pattern: &str, text: &str) -> bool {
    Regex::new(pattern).expect("it's written right").is_match(text)
}

fn strings(tuning: &Value) -> Option<Vec<i32>> {
    let notes = tuning.as_array().filter(|strings| (1..=MOST_STRINGS).contains(&strings.len()))?;
    notes.iter().map(|note| note.as_i64().filter(|note| (0..=127).contains(note)).map(|note| note as i32)).collect()
}

/// The songs, of those Songsterr found, that have this very title, in its order, this artist's first: the song itself, and other
/// tabs of it (as written for another instrument, say, which have no voice).
#[uniffi::export]
pub fn songsterr_found(answer: &str, title: &str, artist: Option<String>) -> Vec<i64> {
    let answer: Value = serde_json::from_str(answer).unwrap_or_default();
    let (title, artist) = (words(title), words(&artist.unwrap_or_default()));
    let said = |value: &Value| words(value.as_str().unwrap_or_default());
    let mut same: Vec<(bool, i64)> = answer
        .as_array()
        .into_iter()
        .flatten()
        .filter(|hit| said(&hit["title"]) == title)
        .filter_map(|hit| Some((said(&hit["artist"]) != artist, hit["songId"].as_i64()?)))
        .collect();
    same.sort_by_key(|(another, _)| *another);
    same.into_iter().map(|(_, id)| id).collect()
}

/// A tab's tracks, from what Songsterr writes of each, as JSON.
#[uniffi::export]
pub fn songsterr_tracks(tracks: Vec<SongsterrTrack>, written: Vec<String>) -> Result<Vec<Track>, Unusable> {
    let wrong = || unusable("its tracks aren't written the way Songsterr writes them");
    let written: Vec<Value> = written.iter().map(|text| serde_json::from_str(text)).collect::<Result<_, _>>().map_err(|_| wrong())?;
    let (lengths, repeats, tempos) = laid_out(&written).ok_or_else(wrong)?;
    let parts = tracks.iter().zip(&written).map(|(track, written)| part(track, written)).collect::<Option<_>>().ok_or_else(wrong)?;
    Score { lengths, tempos, order: played(&repeats)?, parts }.tracks()
}

/// Whether it says something: not null, false, 0, nor empty.
fn says(value: &Value) -> bool {
    match value {
        Value::Null => false,
        Value::Bool(yes) => *yes,
        Value::Number(n) => n.as_f64() != Some(0.0),
        Value::String(text) => !text.is_empty(),
        Value::Array(all) => !all.is_empty(),
        Value::Object(all) => !all.is_empty(),
    }
}

/// How long each bar is, how it's repeated, and the tempos: the track with the most bars says it.
fn laid_out(written: &[Value]) -> Option<(Vec<f64>, Vec<Repeat>, Vec<Tempo>)> {
    let bars = |track: &Value| track["measures"].as_array().map(Vec::len);
    let most = written.iter().map(bars).collect::<Option<Vec<_>>>()?.into_iter().max()?;
    let master = written.iter().find(|track| bars(track) == Some(most))?;
    let (mut lengths, mut repeats, mut signature) = (Vec::new(), Vec::new(), (4.0, 4.0));
    for bar in master["measures"].as_array()? {
        if let Some([beats, unit]) = bar["signature"].as_array().map(Vec::as_slice) {
            signature = (beats.as_f64()?, unit.as_f64().filter(|unit| *unit > 0.0)?);
        }
        lengths.push(signature.0 * 4.0 / signature.1);
        let one = std::slice::from_ref(&bar["alternateEnding"]);
        let endings = bar["alternateEnding"].as_array().map_or(one, Vec::as_slice);
        let times = bar.get("repeat").unwrap_or(&bar["repeatCount"]).as_u64().unwrap_or(0) as usize;
        repeats.push(Repeat {
            starts: bar["repeatStart"] == true,
            plays: if times > 1 { times } else { 0 },
            endings: endings.iter().filter_map(|time| time.as_u64().filter(|time| *time > 0)).map(|time| time as usize).collect(),
        });
    }
    let mut tempos = Vec::new();
    for tempo in master["automations"]["tempo"].as_array().into_iter().flatten() {
        let Some(bpm) = tempo["bpm"].as_f64().filter(|bpm| *bpm > 0.0) else { continue };
        let of = tempo["type"].as_f64().filter(|of| *of > 0.0).unwrap_or(4.0);
        let at = (tempo["position"].as_f64().unwrap_or(0.0) / of).clamp(0.0, 1.0);
        tempos.push(Tempo { bar: tempo["measure"].as_u64()? as usize, at, bpm });
    }
    Some((lengths, repeats, tempos))
}

fn part(track: &SongsterrTrack, written: &Value) -> Option<Part> {
    let own: Option<Vec<i32>> = written["tuning"].as_array().map(|strings| strings.iter().filter_map(Value::as_i64).map(|note| note as i32).collect());
    let tuning = own.or_else(|| track.tuning.clone()).unwrap_or_default();
    let mut bars = Vec::new();
    for bar in written["measures"].as_array()? {
        let beats = bar["voices"][0]["beats"].as_array().into_iter().flatten().filter(|beat| !says(&beat["graceNote"])); // those take no time
        bars.push(beats.map(|written| beat(written, &tuning)).collect::<Option<Vec<_>>>()?);
    }
    let sung = sing(&written["newLyrics"], &mut bars);
    let name = [written["name"].as_str().unwrap_or_default(), &track.name].into_iter().find(|name| !name.is_empty()).map(str::to_owned);
    Some(Part { name: name.unwrap_or_else(|| format!("Track {}", track.part + 1)), bars, sung })
}

fn beat(beat: &Value, tuning: &[i32]) -> Option<Beat> {
    let length = if let Some(duration) = beat.get("duration") {
        4.0 * duration[0].as_f64()? / duration[1].as_f64().filter(|unit| *unit > 0.0)?
    } else {
        let dots = beat["dots"].as_i64().unwrap_or(0) as i32;
        4.0 / beat["type"].as_f64().filter(|kind| *kind > 0.0)? * (2.0 - 0.5f64.powi(dots))
    };
    let sounding = |note: &Value| {
        let open = tuning.get(usize::try_from(note["string"].as_i64()?).ok()?)?;
        (!says(&note["rest"]) && !says(&note["dead"])).then_some((open + note["fret"].as_i64()? as i32, note["tie"] == true))
    };
    let highest = beat["notes"].as_array().into_iter().flatten().filter_map(sounding).max().filter(|_| !says(&beat["rest"]));
    Some(Beat { length, pitch: highest.map(|(pitch, _)| pitch), tied: highest.is_some_and(|(_, tied)| tied), syllable: None })
}

/// Puts the syllables of a track's words on its beats: one a note, in order, from the bar the text starts at, passing over rests
/// and notes tied to the one before. False if no words are written.
fn sing(lyrics: &Value, bars: &mut [Vec<Beat>]) -> bool {
    let Some(first) = lyrics.as_array().into_iter().flatten().find(|line| line["text"].as_str().is_some_and(|text| !text.trim().is_empty())) else {
        return false;
    };
    // "a-way" is two syllables, "a+lot" two words on one note; a hyphen alone holds the syllable before.
    // "[Verse 1]" is for who reads it: it isn't sung.
    let (pattern, label) = (Regex::new(r"[^\s-]+-?").expect("it's written right"), Regex::new(r"\[[^\]]*\]").expect("it's written right"));
    let text = label.replace_all(first["text"].as_str().unwrap_or_default(), " ");
    let mut syllables = pattern.find_iter(&text).map(|found| found.as_str().replace('+', " "));
    let from = first["offset"].as_u64().map_or(0, |bar| bar.saturating_sub(1)) as usize;
    for beat in bars.iter_mut().skip(from).flatten().filter(|beat| beat.pitch.is_some() && !beat.tied) {
        beat.syllable = syllables.next();
    }
    true
}
