//! The words sung, and which song it is by them.

use caseless::Caseless;
use std::collections::HashSet;
use unicode_normalization::UnicodeNormalization;

// Takes of the same song share 25% of their word pairs or more even badly misheard; other songs, 5% at most.
pub const MATCH_SCORE: f64 = 0.15;
const MATCH_MARGIN: f64 = 0.1;
pub const SUGGESTED_SCORE: f64 = 0.03;
pub const SUGGESTED: u32 = 3;
const MIN_WORD_PAIRS: usize = 8;
pub const FEWEST_WORDS: u32 = 20; // heard in a song's original, for its melody to be followed

/// Word pairs made only of these say nothing about which song it is.
const COMMON: &str = "a an and are as at be but by do for from i im in is it its me my no not of oh on or so that the this to we what when you your";

type Pairs = HashSet<(String, String)>;

/// Lowercase, without punctuation or apostrophes: "Don't" is "dont".
#[uniffi::export]
pub fn words(text: &str) -> Vec<String> {
    let plain: String = text.nfkc().default_case_fold().filter(|c| !matches!(c, '\'' | '’')).collect();
    plain.split(|c: char| !c.is_alphanumeric() && c != '_').filter(|word| !word.is_empty()).map(str::to_owned).collect()
}

fn pairs(text: &str) -> Pairs {
    let common = |word: &str| COMMON.split(' ').any(|other| other == word);
    let words = words(text);
    words.windows(2).filter(|w| !(common(&w[0]) && common(&w[1]))).map(|w| (w[0].clone(), w[1].clone())).collect()
}

/// A song you have, with the words heard in each of its takes (or in its original, if it has none).
#[derive(Clone, uniffi::Record)]
pub struct Known {
    pub title: String,
    pub heard: Vec<String>,
}

#[derive(Clone, Debug, uniffi::Record)]
pub struct Match {
    pub title: String,
    pub score: f64,
}

#[derive(Clone, Debug, uniffi::Record)]
pub struct Matches {
    pub ranked: Vec<Match>,
    /// Whether enough was heard, and the first one clearly is it.
    pub sure: bool,
}

/// Your songs, by how many of the words heard they share.
#[uniffi::export]
pub fn matches(lines: Vec<String>, songs: Vec<Known>) -> Matches {
    let heard = pairs(&lines.join(" "));
    let mut ranked: Vec<Match> = songs
        .into_iter()
        .map(|song| {
            let known: Pairs = song.heard.iter().flat_map(|text| pairs(text)).collect();
            let score = if heard.is_empty() { 0.0 } else { heard.intersection(&known).count() as f64 / heard.len() as f64 };
            Match { title: song.title, score }
        })
        .collect();
    ranked.sort_by(|a, b| b.score.total_cmp(&a.score));
    Matches { sure: clear(&heard, &ranked.iter().map(|song| song.score).collect::<Vec<_>>()), ranked }
}

/// A recording that isn't of the song it's given for, by its words: the one of your songs it clearly is instead, if any.
#[derive(Clone, Debug, uniffi::Record)]
pub struct Unlike {
    pub likeliest: Option<String>,
}

/// Whether what's sung in a recording given for `title` isn't what you sing in your takes of it, when you've some (`taken`).
#[uniffi::export]
pub fn sings_another(lines: Vec<String>, title: &str, taken: bool, songs: Vec<Known>) -> Option<Unlike> {
    let found = matches(lines, songs);
    let likeliest = found.ranked.first().filter(|song| found.sure && song.title != title).map(|song| song.title.clone());
    let score = found.ranked.iter().find(|song| song.title == title).map_or(0.0, |song| song.score);
    (taken && score < MATCH_SCORE).then_some(Unlike { likeliest })
}

/// Whether enough was heard, and the first of the songs it was matched with (their scores, the best first) clearly is it.
#[uniffi::export]
pub fn sure(lines: Vec<String>, scores: Vec<f64>) -> bool {
    clear(&pairs(&lines.join(" ")), &scores)
}

fn clear(heard: &Pairs, scores: &[f64]) -> bool {
    let score = |i: usize| scores.get(i).copied().unwrap_or(0.0);
    heard.len() >= MIN_WORD_PAIRS && score(0) >= MATCH_SCORE && score(0) - score(1) >= MATCH_MARGIN
}

/// A line as heard, with its words.
#[derive(Clone, Debug, uniffi::Record)]
pub struct Said {
    pub text: String,
    pub words: Vec<SaidWord>,
}

/// Its times are in seconds.
#[derive(Clone, Debug, uniffi::Record)]
pub struct SaidWord {
    pub text: String,
    pub start: f64,
    pub end: f64,
}

/// Whisper learned from subtitled videos: over an instrument alone, it tends to hear these.
const PHANTOMS: [&str; 12] = [
    "you",
    "bye",
    "thank you",
    "thanks for watching",
    "thank you for watching",
    "thank you so much for watching",
    "please subscribe",
    "music",
    "applause",
    "see you next time",
    "well see you next time",
    "thanks for listening",
];

/// The lines sung, of what Whisper said: without what it only imagines, nor asides, and with each word as words() writes it.
#[uniffi::export]
pub fn sung(lines: Vec<Said>) -> Vec<Said> {
    lines
        .into_iter()
        .filter_map(|line| {
            // An aside can span several words: it's looked for in all of them together.
            let mut text = String::new();
            let places = line.words.iter().map(|word| {
                let from = text.len();
                text.push_str(&word.text);
                (from, text.len(), word.start, word.end)
            });
            let places: Vec<Place> = places.collect();
            cleaned(line.text.as_bytes(), text.as_bytes(), &places)
        })
        .collect()
}

/// Where a word is in its line's text, and when it's sung.
type Place = (usize, usize, f64, f64);

/// None if nothing is sung in it.
fn cleaned(line: &[u8], text: &[u8], places: &[Place]) -> Option<Said> {
    let line = String::from_utf8_lossy(&without_asides(line)).split_whitespace().collect::<Vec<_>>().join(" ");
    let written = words(&line).join(" ");
    if written.is_empty() || PHANTOMS.contains(&written.as_str()) {
        return None;
    }
    let kept = without_asides(text);
    let word = |&(from, to, start, end): &Place| SaidWord { text: words(&String::from_utf8_lossy(&kept[from..to])).join(" "), start, end };
    Some(Said { text: line, words: places.iter().map(word).filter(|word| !word.text.is_empty()).collect() })
}

/// The lines sung, from what Whisper said (cpp/hear.cpp): for each, \x1E, when it starts and ends, then each piece of it: \x1F, when
/// it's over, and its text. Times are in hundredths of a second.
pub fn spoken(said: &[u8]) -> Vec<Said> {
    let mut lines = Vec::new();
    let mut before = 0.0; // when the last piece was over
    for line in said.split(|byte| *byte == 0x1e).skip(1) {
        let mut parts = line.split(|byte| *byte == 0x1f);
        let number = |text: &[u8]| String::from_utf8_lossy(text).trim().parse::<f64>().unwrap_or(0.0) / 100.0;
        let start = parts.next().and_then(|times| times.split(|byte| *byte == b' ').next()).map_or(0.0, number);
        // A piece may be part of a letter: they're made text together.
        let (mut text, mut words) = (Vec::new(), Vec::<Place>::new());
        for part in parts {
            let space = part.iter().position(|byte| *byte == b' ').unwrap_or(part.len());
            let (over, piece) = (number(&part[..space]), part.get(space + 1..).unwrap_or_default());
            let from = text.len();
            text.extend_from_slice(piece);
            let sung = String::from_utf8_lossy(piece).chars().any(|c| c.is_alphanumeric() || c == '\u{fffd}');
            match words.last_mut() {
                Some(word) if !piece.starts_with(b" ") || !sung => {
                    word.1 = text.len();
                    if sung {
                        word.3 = over
                    }
                }
                _ => words.push((from, text.len(), before, over)),
            }
            before = over;
        }
        settle(&mut words, start);
        lines.extend(cleaned(&text, &text, &words));
    }
    lines
}

/// A word starts when the last one is over, or, for the first one after a pause, about when its line does.
fn settle(words: &mut [Place], start: f64) {
    let mut long: Vec<f64> = words.iter().skip(1).map(|(_, _, start, end)| end - start).filter(|long| *long > 0.0).collect();
    long.sort_by(f64::total_cmp);
    let usual = long.get(long.len() / 2).copied().unwrap_or(0.3).min(0.7);
    if let Some(first) = words.first_mut()
        && first.2 < start - 0.5
    {
        first.2 = start.min(first.3 - usual).max(0.0);
    }
}

/// [Music], (guitar strumming) and ♪ blanked out, everything else where it was.
fn without_asides(text: &[u8]) -> Vec<u8> {
    let mut kept = text.to_vec();
    for (open, close) in [(b'[', b']'), (b'(', b')')] {
        let mut from = 0;
        while let Some(start) = kept[from..].iter().position(|byte| *byte == open).map(|i| from + i) {
            let Some(end) = kept[start..].iter().position(|byte| *byte == close).map(|i| start + i) else { break };
            kept[start..=end].fill(b' ');
            from = end + 1;
        }
    }
    for note in ["♪", "♫"].map(str::as_bytes) {
        while let Some(at) = kept.windows(note.len()).position(|bytes| bytes == note) {
            kept[at..at + note.len()].fill(b' ');
        }
    }
    kept
}
