//! Which song it is, by its words (zong's lyrics.py, and library.py's match()).

use caseless::Caseless;
use std::collections::HashSet;
use unicode_normalization::UnicodeNormalization;

const MATCH_SCORE: f64 = 0.15;
const MATCH_MARGIN: f64 = 0.1;
const MIN_WORD_PAIRS: usize = 8;

/// Word pairs made only of these say nothing about which song it is.
const COMMON: &str = "a an and are as at be but by do for from i im in is it its me my no not of oh on or so that the this to we what when you your";

type Pairs = HashSet<(String, String)>;

pub fn words(text: &str) -> Vec<String> {
    let plain: String = text.nfkc().default_case_fold().filter(|c| !matches!(c, '\'' | '’')).collect();
    plain.split(|c: char| !c.is_alphanumeric() && c != '_').filter(|word| !word.is_empty()).map(str::to_owned).collect()
}

fn pairs(text: &str) -> Pairs {
    let common = |word: &str| COMMON.split(' ').any(|other| other == word);
    let words = words(text);
    words.windows(2).filter(|w| !(common(&w[0]) && common(&w[1]))).map(|w| (w[0].clone(), w[1].clone())).collect()
}

/// A song you have, with the words heard in each of its takes (or in its reference, if it has none).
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
    let score = |i: usize| ranked.get(i).map_or(0.0, |song| song.score);
    let sure = heard.len() >= MIN_WORD_PAIRS && score(0) >= MATCH_SCORE && score(0) - score(1) >= MATCH_MARGIN;
    Matches { ranked, sure }
}

/// A line as heard, and its words: how words() writes each, when it starts and when it ends.
type Spoken = (String, Vec<(String, f64, f64)>);

/// Whisper learned from subtitled videos: over an instrument alone, it tends to hear these.
const PHANTOMS: [&str; 12] = [
    "you", "bye", "thank you", "thanks for watching", "thank you for watching", "thank you so much for watching", "please subscribe",
    "music", "applause", "see you next time", "well see you next time", "thanks for listening",
];

/// The lines sung, from what Whisper said (cpp/hear.cpp): for each, \x1E, when it starts and ends, then each piece of it: \x1F, when
/// it's over, and its text. Times are in hundredths of a second.
pub fn spoken(said: &[u8]) -> Vec<Spoken> {
    let mut lines = Vec::new();
    let mut before = 0.0; // when the last piece was over
    for line in said.split(|byte| *byte == 0x1e).skip(1) {
        let mut parts = line.split(|byte| *byte == 0x1f);
        let number = |text: &[u8]| String::from_utf8_lossy(text).trim().parse::<f64>().unwrap_or(0.0) / 100.0;
        let start = parts.next().and_then(|times| times.split(|byte| *byte == b' ').next()).map_or(0.0, number);
        // A piece may be part of a letter: they're made text together.
        let (mut text, mut words) = (Vec::new(), Vec::<(usize, usize, f64, f64)>::new());
        for part in parts {
            let space = part.iter().position(|byte| *byte == b' ').unwrap_or(part.len());
            let (over, piece) = (number(&part[..space]), part.get(space + 1..).unwrap_or_default());
            let from = text.len();
            text.extend_from_slice(piece);
            let sung = String::from_utf8_lossy(piece).chars().any(|c| c.is_alphanumeric() || c == '\u{fffd}');
            match words.last_mut() {
                Some(word) if !piece.starts_with(b" ") || !sung => {
                    word.1 = text.len();
                    if sung { word.3 = over }
                }
                _ => words.push((from, text.len(), before, over)),
            }
            before = over;
        }
        settle(&mut words, start);
        let kept = without_asides(&text);
        let line = String::from_utf8_lossy(&kept).split_whitespace().collect::<Vec<_>>().join(" ");
        let written = self::words(&line).join(" ");
        if written.is_empty() || PHANTOMS.contains(&written.as_str()) {
            continue;
        }
        let timed = words.iter().map(|(from, to, start, end)| (self::words(&String::from_utf8_lossy(&kept[*from..*to])).join(" "), *start, *end));
        lines.push((line, timed.filter(|(word, _, _)| !word.is_empty()).collect()));
    }
    lines
}

/// A word starts when the last one is over, or, for the first one after a pause, about when its line does.
fn settle(words: &mut [(usize, usize, f64, f64)], start: f64) {
    let mut long: Vec<f64> = words.iter().skip(1).map(|(_, _, start, end)| end - start).filter(|long| *long > 0.0).collect();
    long.sort_by(f64::total_cmp);
    let usual = long.get(long.len() / 2).copied().unwrap_or(0.3).min(0.7);
    if let Some(first) = words.first_mut() {
        if first.2 < start - 0.5 {
            first.2 = start.min(first.3 - usual).max(0.0);
        }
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
