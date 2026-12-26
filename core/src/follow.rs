//! A take laid along its song's original, to draw the melody and its words as the take goes (src/zong/replay.py tells how it
//! was tried): each moment of the take is given the moment of the original it sings.

use crate::{
    compare::{Heard, key, likeness, pitch},
    lines::{SungLine, SungWord, Syllable},
    lyrics::words,
    melody::Note,
    rating::{HOP as READING, hundredths, median},
    sound::{bytes, floats},
};
use std::collections::HashMap;

const RECENT: usize = 5; // takes your voice's octave is judged on
pub const HOP: f64 = 0.02; // seconds from one moment of a melody kept all through to the next
const STEP: f64 = 0.04; // seconds: how finely the take is laid along the original…
const MOST_CELLS: f64 = 60e6; // …or coarser, for the two to fit in this many pairs of moments (a 5 minute take and original do)
const FAR: f64 = 2.0; // semitones off the melody's note (in any octave) from which a moment costs the most, 1
const TAKE_ALONE: f32 = 0.8; // the cost of a moment sung in the take and not in the original…
const ORIGINAL_ALONE: f32 = 0.5; // …and of one sung in the original only (a backing voice, a moment the take's wasn't heard)
const UNEVEN: f32 = 0.05; // the cost of going twice as fast as the original, or half as fast, for a moment
const JUMP: f64 = 50.0; // the cost of leaving the original to pick it up elsewhere (for moments of STEP)
const WAIT: f32 = 0.02; // the cost of a moment of the take while the original waits, when nothing is sung…
const WAIT_SUNG: f32 = 1.0; // …and when something is
const WAIT_START: f64 = 15.0; // …and of making it wait
const ROUGHLY: usize = 4; // how many times coarser the take is laid, to find its key
const OTHER_KEY: f64 = 1.5; // semitones from the melody as its instrument plays it, all through, from which a take sings it elsewhere
const MIN_NOTE: f64 = 0.03; // seconds: what's left of a tab's note where the take leaves it isn't drawn if shorter
const WORD: f32 = 0.5; // what a moment on a word heard in both is worth
const WORD_SLACK: f64 = 0.2; // seconds: a word is sung up to this long before or after where it was heard
const RUN: usize = 3; // words in a row heard in both, for them to count
const SAME_WORD: f64 = 0.7; // how alike two words must be to be the same word
const LEAN: f64 = 0.25; // semitones the voice sits from the melody, from which the take is laid again with the melody moved

/// A song's melody as a take of it goes, in the octave nearest its voice. What the take sings twice is there twice, and what it
/// doesn't sing isn't.
#[derive(Clone, uniffi::Record)]
pub struct Followed {
    /// The melody's pitch, as melodies are kept all through.
    pub contour: Vec<u8>,
    /// Those a tab writes, if there's one.
    pub notes: Option<Vec<Note>>,
    pub lines: Vec<SungLine>,
    /// How many semitones above the original's the take's instrument plays, from -6 to 5.
    pub key: i32,
    /// How many semitones above where the instrument plays it the melody is, as the voice sings it there.
    pub apart: i32,
    /// How far from the melody the voice sits all through, in semitones.
    pub lean: f64,
}

/// `sung` and `melody` are their singers' pitch, every fiftieth of a second: semitones from A440, not a number where nobody sings,
/// in 32-bit floats, as bytes. `take` is what was heard in it, if it was kept; `notes`, as a tab writes them; `lines`, as shown.
#[uniffi::export]
pub fn follow(sung: &[u8], take: Option<Heard>, melody: &[u8], original: &Heard, notes: Option<Vec<Note>>, lines: Vec<SungLine>) -> Followed {
    let (sung, melody) = (pitches(sung), pitches(melody));
    let mut theirs = Vec::new();
    for word in lines.iter().flat_map(|line| &line.words) {
        theirs.push(Timed { text: words(&word.text).concat(), start: word.start, end: word.end });
    }
    theirs.retain(|word| !word.text.is_empty());
    let mine: Vec<Timed> = take.iter().flat_map(|take| &take.words).map(|w| Timed { text: w.text.clone(), start: w.start, end: w.end }).collect();
    let laid = lay(&sung, &melody, &anchors(&mine, &theirs));
    let key = take.as_ref().and_then(|take| key(take, original));
    let tuned = take.as_ref().map_or(0.0, |take| tuning(&take.notes, &sung) - tuning(&original.notes, &melody));
    let (up, lean, apart) = drawn_in(laid.moved, key, tuned);
    let key = (key.unwrap_or(0) as i32 + 6) % 12 - 6;
    let (contour, notes, lines) = along(&laid, &sung, &melody, notes.as_deref(), &lines, up);
    Followed { contour, notes, lines, key, apart, lean }
}

/// A voice's pitch all through a recording, from its readings, a hundredth of a second apart: as melodies are kept all through.
#[uniffi::export]
pub fn contour(cents: &[f64], voiced: &[bool]) -> Vec<u8> {
    let each = (HOP / READING).round() as usize;
    let moments: Vec<f32> = cents
        .chunks(each)
        .zip(voiced.chunks(each))
        .map(|(cents, voiced)| {
            let sung: Vec<f64> = cents.iter().zip(voiced).filter(|(_, voiced)| **voiced).map(|(cents, _)| cents / 100.0).collect();
            if sung.is_empty() { f32::NAN } else { hundredths(median(&sung)) as f32 }
        })
        .collect();
    bytes(&moments)
}

/// How many octaves to move a melody to bring it nearest where your voice usually sits, in the latest of these takes of yours, the
/// oldest first. 0 with nothing to go by.
#[uniffi::export]
pub fn octaves(melody: &[u8], takes: Vec<Heard>) -> i32 {
    let sung: Vec<f64> = pitches(melody).into_iter().filter(|p| !p.is_nan()).collect();
    let yours: Vec<f64> = takes.iter().rev().take(RECENT).flat_map(|take| &take.notes).map(pitch).collect();
    if sung.is_empty() || yours.is_empty() { 0 } else { ((median(&yours) - median(&sung)) / 12.0).round_ties_even() as i32 }
}

/// To the hundredth, as they're kept.
fn pitches(bytes: &[u8]) -> Vec<f64> {
    floats(bytes).into_iter().map(|pitch| (f64::from(pitch) * 100.0).round() / 100.0).collect()
}

struct Timed {
    text: String,
    start: f64,
    end: f64,
}

/// From one moment to another, in the take and in the original.
#[derive(Clone, Copy, Debug, PartialEq)]
struct Anchor {
    take: (f64, f64),
    original: (f64, f64),
}

/// Where the same words were heard in both: each word that's one of RUN in a row. A word sung several times in the original is
/// there for each of them.
fn anchors(take: &[Timed], original: &[Timed]) -> Vec<Anchor> {
    let mut known: HashMap<(&str, &str), bool> = HashMap::new();
    let (n, m) = (take.len(), original.len());
    let mut same = vec![false; n * m];
    for (k, mine) in take.iter().enumerate() {
        for (l, other) in original.iter().enumerate() {
            same[k * m + l] = *known.entry((&mine.text, &other.text)).or_insert_with(|| likeness(&mine.text, &other.text) >= SAME_WORD);
        }
    }
    // How many words in a row are the same, up to each pair, and from it.
    let (mut before, mut after) = (vec![0; n * m], vec![0; n * m]);
    for at in (0..n * m).filter(|&at| same[at]) {
        before[at] = 1 + if at >= m && at % m > 0 { before[at - m - 1] } else { 0 };
    }
    for at in (0..n * m).rev().filter(|&at| same[at]) {
        after[at] = 1 + if at + m < n * m && at % m + 1 < m { after[at + m + 1] } else { 0 };
    }
    (0..n * m)
        .filter(|&at| same[at] && before[at] + after[at] > RUN)
        .map(|at| {
            let (mine, other) = (&take[at / m], &original[at % m]);
            Anchor { take: (mine.start, mine.end), original: (other.start, other.end) }
        })
        .collect()
}

/// A take laid along its song's original.
struct Laid {
    /// The stretches of the take that follow the original without leaving it, in the take's order: moments of the take, and those
    /// of the original, in seconds, both going up.
    stretches: Vec<Vec<(f64, f64)>>,
    /// How many semitones above the original's melody the take sings it (0 to 12, octaves aside).
    moved: f64,
}

fn lay(sung: &[f64], melody: &[f64], words: &[Anchor]) -> Laid {
    let mut step = (STEP / HOP).round() as usize;
    while (sung.len() as f64 / step as f64) * (melody.len() as f64 / step as f64) > MOST_CELLS {
        step *= 2;
    }
    // Which of the 12 keys the take sings the melody in: the one it's laid along most cheaply, ROUGHLY.
    let rough = Laying::new(sung, melody, step * ROUGHLY, words);
    let costs: Vec<f32> = std::thread::scope(|scope| {
        let keys: Vec<_> = (0..12)
            .map(|key| {
                let rough = &rough;
                scope.spawn(move || rough.lay(f64::from(key)).cost)
            })
            .collect();
        keys.into_iter().map(|key| key.join().expect("it doesn't fail")).collect()
    });
    let mut moved = (0..12).min_by(|&a, &b| costs[a].total_cmp(&costs[b])).unwrap_or(0) as f64;
    let laying = Laying::new(sung, melody, step, words);
    let mut way = Way::default();
    for _ in 0..3 {
        // …and where between two keys the voice sits: laid again with the melody moved there
        way = laying.lay(moved);
        let off: Vec<f64> = way
            .position
            .iter()
            .zip(&laying.mine)
            .filter_map(|(position, mine)| Some(mine - laying.theirs[position.as_ref()?.round_ties_even() as usize] - moved))
            .filter(|off| !off.is_nan())
            .map(|off| (off + 6.0).rem_euclid(12.0) - 6.0)
            .collect();
        if off.is_empty() {
            break;
        }
        let sits = median(&off);
        moved = (moved + sits).rem_euclid(12.0);
        if sits.abs() < LEAN {
            break;
        }
    }
    let mut stretches: Vec<Vec<(f64, f64)>> = Vec::new();
    for (row, position) in way.position.iter().enumerate() {
        let Some(position) = position else { continue };
        if way.left[row] || row == 0 || way.position[row - 1].is_none() {
            stretches.push(Vec::new());
        }
        stretches.last_mut().expect("there's one, just made if need be").push((laying.at(row as f64), laying.at(*position)));
    }
    Laid { stretches, moved }
}

/// A take and its original, every `step` moments, to lay one along the other.
struct Laying {
    mine: Vec<f64>,
    theirs: Vec<f64>,
    seconds: f64,                     // between two moments
    middle: f64,                      // of a moment, from its start
    worded: Vec<Vec<(usize, usize)>>, // for each moment of the take, the stretches of the original where a word sung then is sung
}

/// The cheapest way through.
#[derive(Default)]
struct Way {
    /// For each moment of the take, the moment of the original it's laid on (between two, when the take goes half as fast).
    /// None while the original waits.
    position: Vec<Option<f64>>,
    /// Whether the take left the original just before it.
    left: Vec<bool>,
    cost: f32,
}

// How a pair of moments is best come to. Following (the low bits): both a moment on, the original two, the take two, or from
// elsewhere in the original.
const ORIGINAL_TWO: u8 = 1;
const TAKE_TWO: u8 = 2;
const ELSEWHERE: u8 = 3;
const HELD: u8 = 4; // it's cheaper to be waiting there than following
const STAYED: u8 = 8; // waiting there, the original was already waiting

impl Laying {
    fn new(sung: &[f64], melody: &[f64], step: usize, words: &[Anchor]) -> Self {
        let (mine, theirs) = (coarser(sung, step), coarser(melody, step));
        let seconds = step as f64 * HOP;
        let moments = |(start, end): (f64, f64), count: usize| {
            (((start - WORD_SLACK) / seconds).max(0.0) as usize, (((end + WORD_SLACK) / seconds).max(0.0) as usize + 1).min(count))
        };
        let mut worded = vec![Vec::new(); mine.len()];
        for word in words {
            let columns = moments(word.original, theirs.len());
            let (first, last) = moments(word.take, mine.len());
            for row in worded.iter_mut().take(last).skip(first) {
                row.push(columns);
            }
        }
        Self { mine, theirs, seconds, middle: (step - 1) as f64 / 2.0 * HOP, worded }
    }

    /// When a moment is, in seconds.
    fn at(&self, moment: f64) -> f64 {
        moment * self.seconds + self.middle
    }

    /// With the melody `moved` semitones up.
    fn lay(&self, moved: f64) -> Way {
        let often = STEP / self.seconds; // what's paid once is paid as for moments of STEP
        let (jump, wait_start) = ((JUMP * often) as f32, (WAIT_START * often) as f32);
        let (n, m) = (self.mine.len(), self.theirs.len());
        let mut way = Way { position: vec![None; n], left: vec![false; n], cost: 0.0 };
        if n == 0 || m == 0 {
            return way;
        }
        let mut how = vec![0u8; n * m];
        let mut came = vec![0; n]; // where in the original the take was before leaving it
        let (mut on, mut waiting) = (vec![0f32; m], vec![0f32; m]);
        let (mut best, mut earlier) = (vec![0f32; m], vec![f32::INFINITY; m]);
        let (mut cost, mut cost_before) = (vec![0f32; m], vec![0f32; m]);
        for (i, how) in how.chunks_exact_mut(m).enumerate() {
            std::mem::swap(&mut cost, &mut cost_before);
            let wait = self.costs(i, moved, &mut cost);
            if i == 0 {
                on.copy_from_slice(&cost);
                waiting.fill(wait);
            } else {
                came[i] = lowest(&best);
                let elsewhere = best[came[i]] + jump;
                for j in 0..m {
                    let mut come = (if j >= 1 { best[j - 1] } else { f32::INFINITY }, 0);
                    let others = [
                        (if j >= 2 { best[j - 2] + UNEVEN } else { f32::INFINITY }, ORIGINAL_TWO),
                        (if j >= 1 { earlier[j - 1] + cost_before[j] + UNEVEN } else { f32::INFINITY }, TAKE_TWO),
                        (elsewhere, ELSEWHERE),
                    ];
                    for other in others {
                        if other.0 < come.0 {
                            come = other;
                        }
                    }
                    let start = on[j] + wait_start;
                    let stayed = waiting[j] <= start;
                    waiting[j] = if stayed { waiting[j] } else { start } + wait;
                    on[j] = cost[j] + come.0;
                    how[j] = come.1 | if stayed { STAYED } else { 0 };
                }
            }
            std::mem::swap(&mut best, &mut earlier);
            for j in 0..m {
                how[j] |= if waiting[j] < on[j] { HELD } else { 0 };
                best[j] = on[j].min(waiting[j]);
            }
            if i == 0 {
                earlier.fill(f32::INFINITY); // the take can't have gone two moments on yet
            }
        }
        let (mut i, mut j) = (n, lowest(&best));
        way.cost = best[j];
        let mut held = how[(n - 1) * m + j] & HELD != 0;
        while i > 0 {
            let row = i - 1;
            let marks = how[row * m + j];
            i -= 1;
            if held {
                held = marks & STAYED != 0;
                continue;
            }
            way.position[row] = Some(j as f64);
            match if row > 0 { marks & 3 } else { 0 } {
                ELSEWHERE => {
                    way.left[row] = true;
                    j = came[row];
                }
                TAKE_TWO => {
                    way.position[row - 1] = Some(j as f64 - 0.5);
                    i -= 1;
                    j -= 1;
                }
                on => j = j.saturating_sub(1 + usize::from(on)),
            }
            held = i > 0 && how[(i - 1) * m + j] & HELD != 0;
        }
        way
    }

    /// What it costs to sing each moment of the original at that moment of the take, and to let the original wait then.
    fn costs(&self, moment: usize, moved: f64, cost: &mut [f32]) -> f32 {
        let mine = self.mine[moment];
        for (cost, theirs) in cost.iter_mut().zip(&self.theirs) {
            *cost = match (mine.is_nan(), theirs.is_nan()) {
                (true, true) => 0.0,
                (true, false) => ORIGINAL_ALONE,
                (false, true) => TAKE_ALONE,
                (false, false) => (((mine - theirs - moved + 6.0).rem_euclid(12.0) - 6.0).abs().min(FAR) / FAR) as f32,
            };
        }
        let mut done = 0; // a moment on two words is worth no more
        let mut columns = self.worded[moment].clone();
        columns.sort_unstable();
        for (first, last) in columns {
            for cost in cost.get_mut(first.max(done)..last).unwrap_or_default() {
                *cost -= WORD;
            }
            done = done.max(last);
        }
        if mine.is_nan() { WAIT } else { WAIT_SUNG }
    }
}

fn lowest(values: &[f32]) -> usize {
    values.iter().enumerate().fold((0, f32::INFINITY), |best, (i, &value)| if value < best.1 { (i, value) } else { best }).0
}

/// The pitch every `step` moments: the first one sung of each.
fn coarser(pitch: &[f64], step: usize) -> Vec<f64> {
    pitch.chunks(step).map(|group| group.iter().copied().find(|p| !p.is_nan()).unwrap_or(f64::NAN)).collect()
}

/// How far from A440 an instrument is tuned, in semitones: a melody's notes are counted from its tuning, the pitch they were read
/// from (`contour`) from A440.
fn tuning(notes: &[Note], contour: &[f64]) -> f64 {
    let apart: Vec<f64> = notes
        .iter()
        .filter_map(|note| {
            let start = (note.start / HOP).round_ties_even() as usize;
            let end = ((note.end / HOP).round_ties_even() as usize).max(start + 1).min(contour.len());
            let held: Vec<f64> = contour.get(start..end)?.iter().copied().filter(|p| !p.is_nan()).collect();
            (!held.is_empty()).then(|| (median(&held) - pitch(note) + 0.5).rem_euclid(1.0) - 0.5)
        })
        .collect();
    if apart.is_empty() { 0.0 } else { median(&apart) }
}

/// Where the melody is drawn for a take that sings it `moved` semitones above the original, its instrument playing `key` semitones
/// above the original's (None: no chords to go by) and tuned `tuned` semitones above it: how many semitones above the original,
/// how far from there the voice sits, and how many semitones that is above where the instrument plays the melody: 0 unless the
/// voice is OTHER_KEY or more from it.
fn drawn_in(moved: f64, key: Option<u32>, tuned: f64) -> (f64, f64, i32) {
    let Some(key) = key.map(f64::from) else {
        // the key the voice sings in, as near as a semitone
        let near = moved.round_ties_even();
        return (near.rem_euclid(12.0), moved - near, 0);
    };
    let lean = (moved - key - tuned + 6.0).rem_euclid(12.0) - 6.0;
    let apart = if lean.abs() >= OTHER_KEY { lean.round_ties_even() } else { 0.0 };
    let up = key + tuned + apart;
    (up.rem_euclid(12.0), (moved - up + 6.0).rem_euclid(12.0) - 6.0, apart as i32)
}

/// The original's melody, `up` semitones up, its notes and its lines, each at the time the take sings it.
fn along(laid: &Laid, sung: &[f64], melody: &[f64], notes: Option<&[Note]>, lines: &[SungLine], up: f64) -> (Vec<u8>, Option<Vec<Note>>, Vec<SungLine>) {
    let heard = |pitch: &[f64]| pitch.iter().copied().filter(|p| !p.is_nan()).collect::<Vec<f64>>();
    let (voice, theirs) = (heard(sung), heard(melody));
    let up = if voice.is_empty() || theirs.is_empty() { up } else { up + 12.0 * ((median(&voice) - median(&theirs) - up) / 12.0).round_ties_even() };
    let mut contour = vec![f32::NAN; sung.len()];
    let (mut placed, mut shown) = (Vec::new(), Vec::new());
    for stretch in &laid.stretches {
        let (first, last) = (stretch[0], stretch[stretch.len() - 1]);
        let around = if stretch.len() > 1 { (stretch[1].0 - first.0) / 2.0 } else { HOP / 2.0 };
        let from = ((first.0 - around) / HOP).ceil().max(0.0) as usize;
        let to = (((last.0 + around) / HOP) as usize + 1).min(sung.len());
        for (frame, shown) in contour.iter_mut().enumerate().take(to).skip(from) {
            let there = between(stretch, frame as f64 * HOP, |knot| knot);
            let at = ((there / HOP).round_ties_even().max(0.0) as usize).min(melody.len() - 1);
            *shown = hundredths(melody[at] + up) as f32;
        }
        let sung_at = |seconds: f64| hundredths(between(stretch, seconds, |(take, original)| (original, take)));
        for note in notes.unwrap_or_default() {
            let (start, end) = (sung_at(note.start), sung_at(note.end));
            if note.end > first.1 && note.start < last.1 && end - start >= MIN_NOTE {
                placed.push(Note { start, end, pitch: hundredths(pitch(note) + up) as f32 });
            }
        }
        for line in lines {
            // a line the take leaves halfway goes where most of it is sung
            let inside = |word: &SungWord| (first.1..=last.1).contains(&word.start);
            let (count, many) = (line.words.iter().filter(|word| inside(word)).count(), line.words.len());
            if 2 * count > many || many > 0 && 2 * count == many && inside(&line.words[0]) {
                let words: Vec<SungWord> = line
                    .words
                    .iter()
                    .map(|word| SungWord {
                        text: word.text.clone(),
                        start: sung_at(word.start),
                        end: sung_at(word.end),
                        syllables: word.syllables.iter().map(|part| Syllable { since: sung_at(part.since), ..*part }).collect(),
                    })
                    .collect();
                let end = words.iter().map(|word| word.end).fold(f64::MIN, f64::max);
                shown.push(SungLine { text: line.text.clone(), start: words[0].start, end, words });
            }
        }
    }
    placed.sort_by(|a, b| a.start.total_cmp(&b.start).then(a.end.total_cmp(&b.end)).then(a.pitch.total_cmp(&b.pitch)));
    shown.sort_by(|a, b| a.start.total_cmp(&b.start));
    (bytes(&contour), notes.is_some().then_some(placed), shown)
}

/// Where that is on the line through these points, `by` saying which way they're read; past either end, where the end is.
fn between(points: &[(f64, f64)], x: f64, by: impl Fn((f64, f64)) -> (f64, f64)) -> f64 {
    let next = points.partition_point(|&point| by(point).0 <= x);
    if next == 0 {
        return by(points[0]).1;
    }
    let (from, y) = by(points[next - 1]);
    points.get(next).map_or(y, |&to| {
        let to = by(to);
        ((to.1 - y) / (to.0 - from)).mul_add(x - from, y)
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    const FIRST: &str = "the lanterns swing above the harbor wall we counted ships until the evening fall and";
    const SECOND: &str = "your coat was wet with salt and rain and every bell was ringing out your name so";

    /// Two tunes: a verse and a chorus, no two notes in a row the same.
    const VERSE: [i32; 16] = [0, -5, 2, 7, 4, -3, 5, 0, -7, 2, -2, 4, 7, -5, 0, 5];
    const CHORUS: [i32; 16] = [0, 4, -2, 5, -7, 7, 2, -3, 0, -5, 4, 2, -7, 0, 7, -2];

    enum Part<'a> {
        Rest(f64),
        Tune(&'a [i32]), // each note held 0.4 s of every 0.5 s
    }
    use Part::{Rest, Tune};

    /// A singer's pitch, at `pace` times the tempo, `up` semitones up.
    fn sung(parts: &[Part], pace: f64, up: f64) -> Vec<f64> {
        let moments = |seconds: f64| (seconds / pace / HOP).round() as usize;
        let mut pitch = Vec::new();
        for part in parts {
            match part {
                Rest(seconds) => pitch.extend(vec![f64::NAN; moments(*seconds)]),
                Tune(notes) => {
                    for note in *notes {
                        pitch.extend(vec![f64::from(*note) + up; moments(0.4)]);
                        pitch.extend(vec![f64::NAN; moments(0.1)]);
                    }
                }
            }
        }
        pitch
    }

    /// The verse from 4 s to 12, the chorus from 14 to 22.
    fn original() -> Vec<f64> {
        sung(&[Rest(4.0), Tune(&VERSE), Rest(2.0), Tune(&CHORUS), Rest(3.0)], 1.0, 0.0)
    }

    /// The moments of the take from `start` to `end`: when they are, and what they're laid on.
    fn laid_on(laid: &Laid, start: f64, end: f64) -> Vec<(f64, f64)> {
        laid.stretches.iter().flatten().copied().filter(|(at, _)| (start..=end).contains(at)).collect()
    }

    fn follows(laid: &Laid, start: f64, end: f64, there: impl Fn(f64) -> f64) {
        let knots = laid_on(laid, start, end);
        assert!(knots.len() as f64 > 0.8 * (end - start) / STEP, "only {} moments followed", knots.len());
        assert!(knots.iter().all(|(at, on)| (on - there(*at)).abs() < 0.15), "{knots:?}");
    }

    fn words_from(text: &str, start: f64) -> Vec<Timed> {
        // one on each note of a tune
        text.split(' ')
            .enumerate()
            .map(|(i, word)| {
                let start = start + 0.5 * i as f64;
                Timed { text: word.into(), start, end: start + 0.4 }
            })
            .collect()
    }

    #[test]
    fn a_take_is_followed_at_its_own_tempo_in_its_own_key_after_its_own_intro() {
        // Slower, an octave down and a little over 3 semitones up.
        let take = sung(&[Rest(9.0), Tune(&VERSE), Rest(2.0), Tune(&CHORUS)], 0.8, 3.3 - 12.0);
        let laid = lay(&take, &original(), &[]);
        assert!((laid.moved - 3.3).abs() < 0.05);
        for (start, there) in [(9.0 / 0.8, 4.0), (19.0 / 0.8, 14.0)] {
            follows(&laid, start + 0.5, start + 9.5, |at| there + (at - start) * 0.8);
        }
    }

    #[test]
    fn a_part_left_out_and_a_part_sung_again_are_followed() {
        let original = sung(&[Rest(4.0), Tune(&VERSE), Rest(12.0), Tune(&CHORUS), Rest(3.0)], 1.0, 0.0); // a solo before the chorus
        let take = sung(&[Rest(1.0), Tune(&VERSE), Rest(1.0), Tune(&CHORUS), Rest(1.0), Tune(&CHORUS)], 1.0, 0.0); // none, and it twice
        let laid = lay(&take, &original, &[]);
        follows(&laid, 1.5, 8.5, |at| at + 3.0);
        for start in [10.0, 19.0] {
            follows(&laid, start + 0.5, start + 7.5, |at| 24.0 + at - start);
        }
        assert!(laid.stretches.len() >= 3, "it left the original twice");
    }

    #[test]
    fn the_original_waits_through_a_break_of_the_takes_own() {
        let laid = lay(&sung(&[Rest(2.0), Tune(&VERSE), Rest(20.0), Tune(&CHORUS)], 1.0, 0.0), &original(), &[]);
        assert!(laid_on(&laid, 14.0, 26.0).is_empty(), "nothing of the melody is drawn meanwhile");
        follows(&laid, 30.5, 37.5, |at| at - 16.0);
    }

    #[test]
    fn the_words_tell_which_verse_a_take_sings() {
        let original = sung(&[Rest(2.0), Tune(&VERSE), Rest(2.0), Tune(&VERSE), Rest(2.0)], 1.0, 0.0); // to the same tune
        let heard: Vec<Timed> = words_from(FIRST, 2.0).into_iter().chain(words_from(SECOND, 12.0)).collect();
        let mut misheard = words_from(SECOND, 1.0);
        for i in [3, 9] {
            misheard[i].text = "yeah".into();
        }
        let take = sung(&[Rest(1.0), Tune(&VERSE), Rest(1.0)], 1.0, 0.0);
        follows(&lay(&take, &original, &anchors(&misheard, &heard)), 1.5, 8.5, |at| at + 11.0);
    }

    #[test]
    fn words_count_where_three_in_a_row_were_heard_in_both_each_time_they_are_sung() {
        let original: Vec<Timed> = [10.0, 20.0].into_iter().flat_map(|start| words_from("fall back into place", start)).collect();
        let take = words_from("oh fall bak into the place", 1.0); // "bak" is "back", misheard
        let found: Vec<(f64, f64)> = anchors(&take, &original).iter().map(|anchor| (anchor.take.0, anchor.original.0)).collect();
        assert_eq!(found, [(1.5, 10.0), (1.5, 20.0), (2.0, 10.5), (2.0, 20.5), (2.5, 11.0), (2.5, 21.0)]); // not "place", after "the"
        assert!(anchors(&take, &[]).is_empty() && anchors(&[], &original).is_empty());
    }

    #[test]
    fn a_take_with_no_singing_is_laid_nowhere_without_failing() {
        for (take, melody) in [(vec![f64::NAN; 500], original()), (original(), vec![f64::NAN; 500]), (Vec::new(), original()), (original(), Vec::new())] {
            assert!(lay(&take, &melody, &[]).moved.is_finite());
        }
    }

    #[test]
    fn the_melody_is_drawn_as_the_take_goes_in_the_octave_of_its_voice() {
        // The take sings the original's 10th to 12th second from its 1st, then again from its 5th, an octave down.
        let stretch = |from: f64| (0..51).map(|i| (from + 0.04 * f64::from(i), 10.0 + 0.04 * f64::from(i))).collect();
        let laid = Laid { stretches: vec![stretch(1.0), stretch(5.0)], moved: 2.0 };
        let held = |parts: &[(usize, f64)]| parts.iter().flat_map(|&(long, pitch)| vec![pitch; long]).collect::<Vec<f64>>();
        let melody = held(&[(500, f64::NAN), (50, 7.0), (50, 9.0), (100, f64::NAN)]);
        let mine = held(&[(50, f64::NAN), (100, -3.0), (250, f64::NAN)]);
        let notes = [(9.0, 10.5, 7.0), (11.0, 13.0, 9.0), (20.0, 21.0, 4.0)].map(|(start, end, pitch)| Note { start, end, pitch });
        let word = |text: &str, start, end, syllables: &[(u32, f64)]| SungWord {
            text: text.into(),
            start,
            end,
            syllables: syllables.iter().map(|&(letters, since)| Syllable { letters, since }).collect(),
        };
        let lines = [
            SungLine {
                text: "Fall back".into(),
                start: 10.2,
                end: 11.8,
                words: vec![word("fall", 10.2, 10.6, &[]), word("back", 11.0, 11.8, &[(2, 11.0), (4, 11.4)])],
            },
            SungLine { text: "into place".into(), start: 13.0, end: 14.0, words: vec![word("into", 13.0, 13.4, &[]), word("place", 13.4, 14.0, &[])] },
        ];

        let (contour, placed, shown) = along(&laid, &mine, &melody, Some(&notes), &lines, 2.0);

        let drawn = floats(&contour);
        assert_eq!(drawn.len(), mine.len());
        assert_eq!([75, 275, 125, 325].map(|i| drawn[i]), [-3.0, -3.0, -1.0, -1.0]); // nearest the voice
        assert!(drawn[20].is_nan() && drawn[200].is_nan(), "nothing where the take sings none of it");
        let placed: Vec<(f64, f64, f32)> = placed.unwrap().iter().map(|note| (note.start, note.end, note.pitch)).collect();
        assert_eq!(placed, [(1.0, 1.5, -3.0), (2.0, 3.0, -1.0), (5.0, 5.5, -3.0), (6.0, 7.0, -1.0)]); // cut where it's left
        let times: Vec<(&str, f64, f64)> = shown.iter().map(|line| (line.text.as_str(), line.start, line.end)).collect();
        assert_eq!(times, [("Fall back", 1.2, 2.8), ("Fall back", 5.2, 6.8)]);
        assert_eq!(shown[1].words[1].syllables.iter().map(|part| (part.letters, part.since)).collect::<Vec<_>>(), [(2, 6.0), (4, 6.4)]);
        assert!(along(&laid, &mine, &melody, None, &[], 2.0).1.is_none(), "there's no tab");
    }

    #[test]
    fn the_melody_is_drawn_in_the_instruments_key_unless_the_voice_is_nowhere_near() {
        for (moved, key, tuned, drawn, lean, apart) in [
            (0.1, Some(0), 0.0, 0.0, 0.1, 0),   // in the instrument's key, a little over the melody
            (1.7, Some(2), 0.2, 2.2, -0.5, 0),  // a capo on the second fret, tuned a little sharp: the voice half a semitone under
            (10.9, Some(0), 0.0, 0.0, -1.1, 0), // a semitone under the guitar all through: still drawn where the guitar plays it
            (5.2, Some(0), 0.0, 5.0, 0.2, 5),   // a fourth over the melody as the guitar plays it: drawn where it's sung
            (7.1, Some(2), 0.0, 7.0, 0.1, 5),
            (7.4, None, 0.0, 7.0, 0.4, 0), // no chords to go by: the key the voice sings in
        ] {
            let found = drawn_in(moved, key, tuned);
            assert!((found.0 - drawn).abs() < 1e-9 && (found.1 - lean).abs() < 1e-9 && found.2 == apart, "{moved}: {found:?}");
        }
    }

    #[test]
    fn an_instruments_tuning_is_read_from_its_notes_and_the_pitch_they_were_heard_at() {
        let contour: Vec<f64> = [f64::NAN, 3.2, f64::NAN, -4.8].into_iter().flat_map(|pitch| vec![pitch; 50]).collect();
        let note = |start, end, pitch| Note { start, end, pitch };
        assert!((tuning(&[note(1.0, 2.0, 3.0), note(3.0, 4.0, -5.0)], &contour) - 0.2).abs() < 1e-9);
        assert!(tuning(&[], &contour) == 0.0 && tuning(&[note(0.0, 0.5, 3.0)], &contour) == 0.0, "none heard");
    }
}
