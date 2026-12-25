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
