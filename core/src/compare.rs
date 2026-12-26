//! A take against its song's melody (src/zong/melody.py tells why it's done this way).

use crate::{
    lyrics::{FEWEST_WORDS, MATCH_SCORE, SUGGESTED, SUGGESTED_SCORE},
    melody::Note,
    rating::median,
    sound::floats,
};
use std::collections::{BTreeSet, HashMap};

const SAME_WORD: f64 = 0.7; // how alike two words are to be taken for the same one, misheard or not
const LEAST_SCORE: f64 = 4.0; // of a line's words with the original's: about 3 words
const SLACK: f64 = 0.15; // seconds: a note starting this close to a word is sung on it
const FEWEST_NOTES: usize = 3; // of a line
const FEWEST_LINES: usize = 3; // of a take
const FIFTH_MARGIN: f64 = 0.1; // how much closer the chords must be a fifth away than in the original's key
const FAR: f64 = 60.0; // cents: lines that far are pointed out…
const CLOSE: f64 = 20.0; // …and so are those that close…
const MOST: usize = 3; // …this many of each
const OCTAVE: usize = 12;

#[derive(Clone, uniffi::Record)]
pub struct HeardWord {
    pub text: String, // as words() writes it
    pub start: f64,
    pub end: f64,
    pub line: u32,
}

/// What's kept of a take, or of an original, to compare them.
#[derive(Clone, uniffi::Record)]
pub struct Heard {
    pub lines: Vec<String>,
    pub words: Vec<HeardWord>,
    /// In semitones from the A the instrument is tuned to.
    pub notes: Vec<Note>,
    /// The instrument's 12 notes under each word, if there's one: 32-bit floats, as bytes.
    pub chords: Option<Vec<u8>>,
}

/// One of the take's lines: `cents` is how far it is from the melody, under it if negative.
#[derive(Clone, Debug, uniffi::Record)]
pub struct Line {
    pub start: f64,
    pub text: String,
    pub cents: f64,
}

/// One of the original's lines, as sung in one of the take's.
#[derive(Clone, Debug, uniffi::Record)]
pub struct Passage {
    pub line: u32,
    pub start: f64,
    pub end: f64,
    pub cents: f64,
}

#[derive(Clone, Debug, uniffi::Record)]
pub struct Comparison {
    /// How many semitones above the original it's played, from 0 to 11…
    pub shift: u32,
    /// …by its chords. Without an instrument, it's the key the voice fits best.
    pub by_instrument: bool,
    pub lines: Vec<Line>,
    pub sung: Vec<Passage>,
    /// How far the lines typically are from the melody, and on which side of it.
    pub typical: f64,
    pub lean: f64,
}

/// A line that stands out: when it is in the take, and how far from the melody, as it's shown.
#[derive(Clone, Debug, uniffi::Record)]
pub struct Remark {
    pub time: String,
    pub text: String,
    pub off: String,
}

/// What the apps say of them themselves goes by.
#[derive(Clone, Copy, uniffi::Record)]
pub struct Limits {
    /// How far from the melody a line is pointed out for being far, and for being close.
    pub far_cents: f64,
    pub close_cents: f64,
    /// How much of its words a take shares with a song at least, to be of it.
    pub match_score: f64,
    /// When it isn't clear which song a take is, how much it shares with yours at least for them to be suggested, and how many.
    pub suggested_score: f64,
    pub suggested: u32,
    /// Heard in a song's original at least, for its melody to be followed.
    pub fewest_words: u32,
}

#[uniffi::export]
pub fn limits() -> Limits {
    Limits { far_cents: FAR, close_cents: CLOSE, match_score: MATCH_SCORE, suggested_score: SUGGESTED_SCORE, suggested: SUGGESTED, fewest_words: FEWEST_WORDS }
}

/// The lines furthest from the melody (60 cents or more), the furthest first.
#[uniffi::export]
pub fn furthest(comparison: &Comparison) -> Vec<Line> {
    standing_out(comparison, |off| off >= FAR, |a, b| b.total_cmp(a))
}

/// The lines closest to it (20 cents or less), the closest first.
#[uniffi::export]
pub fn closest(comparison: &Comparison) -> Vec<Line> {
    standing_out(comparison, |off| off <= CLOSE, f64::total_cmp)
}

fn standing_out(comparison: &Comparison, keep: impl Fn(f64) -> bool, order: impl Fn(&f64, &f64) -> std::cmp::Ordering) -> Vec<Line> {
    let mut lines: Vec<Line> = comparison.lines.iter().filter(|line| keep(line.cents.abs())).cloned().collect();
    lines.sort_by(|a, b| order(&a.cents.abs(), &b.cents.abs()));
    lines.truncate(MOST);
    lines
}

/// Those furthest(), then those closest().
#[uniffi::export]
pub fn remarks(comparison: &Comparison) -> Vec<Vec<Remark>> {
    let remark = |line: &Line| {
        let (seconds, cents) = (line.start as u32, line.cents.abs().round_ties_even());
        let side = if cents == 0.0 {
            ""
        } else if line.cents < 0.0 {
            " under"
        } else {
            " over"
        };
        Remark { time: format!("{}:{:02}", seconds / 60, seconds % 60), text: line.text.clone(), off: format!("{cents}¢{side}") }
    };
    [furthest(comparison), closest(comparison)].iter().map(|lines| lines.iter().map(remark).collect()).collect()
}

/// How many semitones above the original's the take's instrument plays, from 0 to 11. None if there are no chords to tell by,
/// or no words they share.
#[uniffi::export]
pub fn key(take: &Heard, original: &Heard) -> Option<u32> {
    played(take, original, &align(&take.words, &original.words)).map(|shift| shift as u32)
}

/// None if too little of it is what the original sings.
#[uniffi::export]
pub fn compare(take: &Heard, original: &Heard) -> Option<Comparison> {
    let pairs = align(&take.words, &original.words);
    let (mine, theirs) = (notes_on_words(take), notes_on_words(original));
    let mut compared = Vec::new(); // the take's word, the original's, and how far the note is, in semitones
    for &(word, other) in &pairs {
        let (sung, meant) = (&mine[word], &theirs[other]);
        if meant.is_empty() {
            continue;
        }
        for (i, &note) in sung.iter().enumerate() {
            let at = (i * (meant.len() - 1)) as f64 / (sung.len() - 1).max(1) as f64; // spread over the original's, in order
            let target = pitch(&original.notes[meant[at.round_ties_even() as usize]]).round_ties_even();
            compared.push((word, other, pitch(&take.notes[note]) - target));
        }
    }
    if compared.is_empty() {
        return None;
    }
    let off = |away: f64, shift: usize| 100.0 * ((away - shift as f64 + 6.0).rem_euclid(12.0) - 6.0);
    let by_chords = played(take, original, &pairs);
    let shift =
        by_chords.unwrap_or_else(|| first_most((0..OCTAVE).map(|shift| compared.iter().filter(|(_, _, away)| off(*away, shift).abs() < 50.0).count() as f64)));
    let typical_of = |notes: &[&(usize, usize, f64)]| median(&notes.iter().map(|(_, _, away)| off(*away, shift)).collect::<Vec<_>>());

    let mut lines = Vec::new();
    for line in compared.iter().map(|(word, ..)| take.words[*word].line).collect::<BTreeSet<_>>() {
        let notes: Vec<_> = compared.iter().filter(|(word, ..)| take.words[*word].line == line).collect();
        if notes.len() >= FEWEST_NOTES {
            let start = take.words.iter().find(|word| word.line == line)?.start;
            lines.push(Line { start, text: take.lines[line as usize].clone(), cents: typical_of(&notes) });
        }
    }
    if lines.len() < FEWEST_LINES {
        return None;
    }

    let both = |&(word, other, _): &(usize, usize, f64)| (take.words[word].line, original.words[other].line);
    let mut order = Vec::new();
    for lines in compared.iter().map(both) {
        if !order.contains(&lines) {
            order.push(lines);
        }
    }
    let mut sung = Vec::new();
    for lines in order {
        let notes: Vec<_> = compared.iter().filter(|note| both(note) == lines).collect();
        if notes.len() >= FEWEST_NOTES {
            let (first, last) = (notes.iter().map(|n| n.0).min()?, notes.iter().map(|n| n.0).max()?);
            sung.push(Passage { line: lines.1, start: take.words[first].start, end: take.words[last].end, cents: typical_of(&notes) });
        }
    }
    let cents: Vec<f64> = lines.iter().map(|line| line.cents).collect();
    let typical = median(&cents.iter().map(|x| x.abs()).collect::<Vec<_>>());
    Some(Comparison { shift: shift as u32, by_instrument: by_chords.is_some(), lines, sung, typical, lean: median(&cents) })
}

/// As it's kept: to the thousandth of a semitone.
pub fn pitch(note: &Note) -> f64 {
    (f64::from(note.pitch) * 1000.0).round() / 1000.0
}

fn first_most(values: impl Iterator<Item = f64>) -> usize {
    values.enumerate().fold((0, f64::NEG_INFINITY), |best, (i, value)| if value > best.1 { (i, value) } else { best }).0
}

/// How many semitones above the original's the take's instrument plays, by the chords under the same words.
fn played(take: &Heard, original: &Heard, pairs: &[(usize, usize)]) -> Option<usize> {
    let (mine, theirs) = (floats(take.chords.as_ref()?), floats(original.chords.as_ref()?));
    if pairs.is_empty() {
        return None;
    }
    let closeness: Vec<f64> = (0..OCTAVE)
        .map(|shift| {
            let alike = |&(word, other): &(usize, usize)| -> f64 {
                (0..OCTAVE).map(|i| f64::from(mine[word * OCTAVE + i]) * f64::from(theirs[other * OCTAVE + (i + OCTAVE - shift) % OCTAVE])).sum()
            };
            pairs.iter().map(alike).sum::<f64>() / pairs.len() as f64
        })
        .collect();
    let shift = first_most(closeness.iter().copied());
    Some(if matches!(shift, 5 | 7) && closeness[shift] - closeness[0] < FIFTH_MARGIN { 0 } else { shift })
}

/// Each of the take's lines placed where it fits best in the original: the words that are the same, in each.
fn align(take: &[HeardWord], original: &[HeardWord]) -> Vec<(usize, usize)> {
    let mut known: HashMap<&str, Vec<f64>> = HashMap::new();
    let mut lines: Vec<(u32, Vec<usize>)> = Vec::new();
    for (i, word) in take.iter().enumerate() {
        match lines.iter_mut().find(|(line, _)| *line == word.line) {
            Some((_, rows)) => rows.push(i),
            None => lines.push((word.line, vec![i])),
        }
        known.entry(&word.text).or_insert_with(|| {
            let mut seen: HashMap<&str, f64> = HashMap::new();
            original.iter().map(|other| *seen.entry(&other.text).or_insert_with(|| likeness(&word.text, &other.text))).collect()
        });
    }
    let place_line = |rows: &Vec<usize>| {
        let alike: Vec<&[f64]> = rows.iter().map(|&i| known[take[i].text.as_str()].as_slice()).collect();
        place(&alike).into_iter().map(|(i, j)| (rows[i], j)).collect::<Vec<_>>()
    };
    lines.iter().flat_map(|(_, rows)| place_line(rows)).collect()
}

/// How alike two words are, from 0 to 1, as Python's difflib has it. 0 if their lengths alone tell they aren't the same.
pub fn likeness(one: &str, other: &str) -> f64 {
    let (a, b): (Vec<char>, Vec<char>) = (one.chars().collect(), other.chars().collect());
    let both = (a.len() + b.len()) as f64;
    if (2 * a.len().min(b.len())) as f64 >= SAME_WORD * both { (2 * shared(&a, &b)) as f64 / both } else { 0.0 }
}

/// How many letters are in the longest stretch they share, and those on either side of it.
fn shared(a: &[char], b: &[char]) -> usize {
    let (mut at, mut long) = ((0, 0), 0);
    for i in 0..a.len() {
        for j in 0..b.len() {
            let same = a[i..].iter().zip(&b[j..]).take_while(|(x, y)| x == y).count();
            if same > long {
                (at, long) = ((i, j), same);
            }
        }
    }
    if long == 0 { 0 } else { long + shared(&a[..at.0], &b[..at.1]) + shared(&a[at.0 + long..], &b[at.1 + long..]) }
}

#[derive(Clone, Copy, PartialEq)]
enum Move {
    Stop,
    Both,
    Mine,
    Theirs,
}

/// Where a line fits best (Smith-Waterman): the same word scores up to 2, another one -1, and so does leaving one out.
fn place(alike: &[&[f64]]) -> Vec<(usize, usize)> {
    let long = alike.first().map_or(0, |row| row.len());
    let mut score = vec![vec![0.0; long + 1]; alike.len() + 1];
    let mut moves = vec![vec![Move::Stop; long + 1]; alike.len() + 1];
    let (mut best, mut end) = (0.0, (0, 0));
    for i in 1..=alike.len() {
        for j in 1..=long {
            let like = alike[i - 1][j - 1];
            let both = score[i - 1][j - 1] + if like >= SAME_WORD { 2.0 * like } else { -1.0 };
            let mut most = (0.0, Move::Stop);
            for option in [(both, Move::Both), (score[i - 1][j] - 1.0, Move::Mine), (score[i][j - 1] - 1.0, Move::Theirs)] {
                if option.0 > most.0 {
                    most = option;
                }
            }
            (score[i][j], moves[i][j]) = most;
            if most.0 > best {
                (best, end) = (most.0, (i, j));
            }
        }
    }
    let mut found = Vec::new();
    if best < LEAST_SCORE {
        return found;
    }
    let (mut i, mut j) = end;
    while moves[i][j] != Move::Stop {
        if moves[i][j] == Move::Both && alike[i - 1][j - 1] >= SAME_WORD {
            found.push((i - 1, j - 1));
        }
        (i, j) = match moves[i][j] {
            Move::Both => (i - 1, j - 1),
            Move::Mine => (i - 1, j),
            _ => (i, j - 1),
        };
    }
    found.reverse();
    found
}

/// The notes sung on each word: those that start on it or close to it, each on the word it's on the longest.
fn notes_on_words(heard: &Heard) -> Vec<Vec<usize>> {
    let mut on = vec![Vec::new(); heard.words.len()];
    for (i, note) in heard.notes.iter().enumerate() {
        let mut most: Option<(f64, usize)> = None;
        for (j, word) in heard.words.iter().enumerate() {
            if note.start >= word.start - SLACK && note.start <= word.end + SLACK {
                let long = note.end.min(word.end) - note.start.max(word.start);
                if most.is_none_or(|(longest, _)| long > longest) {
                    most = Some((long, j));
                }
            }
        }
        if let Some((_, word)) = most {
            on[word].push(i);
        }
    }
    on
}
