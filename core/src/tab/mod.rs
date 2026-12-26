//! A song's melody as a tab writes it (src/zong/tab.py tells why, and how it was tried): read from Songsterr or a Guitar Pro file,
//! timed, and laid over the song's recording.

mod guitar_pro;
mod place;
mod songsterr;

use crate::lines::{TabSyllable, TabWord};

pub use guitar_pro::guitar_pro;
pub use place::{Placed, place};
pub use songsterr::{SongsterrSong, SongsterrTrack, songsterr_found, songsterr_song, songsterr_tracks};

/// Why a tab can't be used, to go on a sentence about it.
#[derive(Debug, thiserror::Error, uniffi::Error)]
#[uniffi(flat_error)]
pub enum Unusable {
    #[error("{0}")]
    Tab(String),
}

fn unusable(why: impl Into<String>) -> Unusable {
    Unusable::Tab(why.into())
}

/// A note of a tab, in seconds from the tab's start.
#[derive(Clone, Copy, Debug, uniffi::Record)]
pub struct TabNote {
    pub start: f64,
    pub end: f64,
    /// Its MIDI number.
    pub pitch: i32,
}

#[derive(Clone, Debug, uniffi::Record)]
pub struct Track {
    pub name: String,
    /// One at a time: of several at once, the highest.
    pub notes: Vec<TabNote>,
    /// The words sung on them, where the tab writes them (Songsterr's do, under a voice).
    pub words: Option<Vec<TabWord>>,
}

/// A tab as read, before its notes are timed.
struct Score {
    lengths: Vec<f64>, // each bar's, in quarter notes
    tempos: Vec<Tempo>,
    order: Vec<usize>, // the bars, in the order they're played
    parts: Vec<Part>,
}

#[derive(Clone, Copy)]
struct Tempo {
    bar: usize,
    at: f64,  // how far into it, from 0 to 1
    bpm: f64, // quarter notes a minute
}

struct Part {
    name: String,
    bars: Vec<Vec<Beat>>,
    sung: bool, // the tab writes words under it
}

struct Beat {
    length: f64, // in quarter notes
    pitch: Option<i32>,
    tied: bool, // to the one before
    /// What's sung on it. Ending in "-", it goes on into the next, as a word's syllables are written.
    syllable: Option<String>,
}

impl Score {
    /// Each track as the notes it plays.
    fn tracks(mut self) -> Result<Vec<Track>, Unusable> {
        self.tempos.sort_by(|a, b| a.bar.cmp(&b.bar).then(a.at.total_cmp(&b.at)).then(a.bpm.total_cmp(&b.bpm)));
        if self.tempos.is_empty() {
            return Err(unusable("its score has no tempo"));
        }
        Ok(self.parts.iter().map(|part| self.track(part)).collect())
    }

    /// Seconds from a bar's start to `at` quarter notes into it.
    fn clock(&self, bar: usize, at: f64) -> f64 {
        let before = self.tempos.iter().rev().find(|t| t.bar < bar || t.bar == bar && t.at <= 0.0).unwrap_or(&self.tempos[0]);
        let within = self.tempos.iter().filter(|t| t.bar == bar && t.at > 0.0).map(|t| (t.at * self.lengths[bar], 60.0 / t.bpm));
        let changes: Vec<(f64, f64)> = std::iter::once((0.0, 60.0 / before.bpm)).chain(within).collect();
        changes.iter().enumerate().fold(0.0, |total, (k, &(start, each))| {
            let end = changes.get(k + 1).map_or(f64::INFINITY, |next| next.0);
            total + (at.min(end) - start).max(0.0) * each
        })
    }

    fn track(&self, part: &Part) -> Track {
        let mut notes: Vec<TabNote> = Vec::new();
        let mut said = Vec::new(); // what's sung, and the note it's sung on
        let (mut now, mut ringing) = (0.0, false); // whether a tie would carry the last note on
        for &bar in &self.order {
            let mut at = 0.0;
            for beat in part.bars.get(bar).map_or(&[][..], Vec::as_slice) {
                let (start, end) = (now + self.clock(bar, at), now + self.clock(bar, at + beat.length));
                match (beat.pitch, notes.last_mut()) {
                    (None, _) => ringing = false,
                    (Some(pitch), Some(last)) if beat.tied && ringing && last.pitch == pitch => last.end = end,
                    (Some(pitch), _) => {
                        notes.push(TabNote { start, end, pitch });
                        ringing = true;
                        if let Some(syllable) = beat.syllable.as_deref().filter(|syllable| !syllable.is_empty()) {
                            said.push((syllable, notes.len() - 1));
                        }
                    }
                }
                at += beat.length;
            }
            now += self.clock(bar, self.lengths[bar]);
        }
        Track { name: part.name.clone(), words: part.sung.then(|| joined(&said, &notes)), notes }
    }
}

/// The syllables sung on notes, joined into words: one ending in "-" goes on into the next.
fn joined(said: &[(&str, usize)], notes: &[TabNote]) -> Vec<TabWord> {
    let (mut words, mut parts) = (Vec::new(), Vec::new());
    for (k, &(syllable, note)) in said.iter().enumerate() {
        parts.push((syllable.trim_end_matches('-'), note));
        if syllable.ends_with('-') && said.get(k + 1).is_some_and(|next| next.1 == note + 1) {
            continue; // the word goes on, on the next note
        }
        let text: String = parts.iter().map(|(part, _)| *part).collect();
        if !text.is_empty() {
            let several = parts.len() > 1;
            let syllables = parts
                .iter()
                .filter(|(part, _)| several && !part.is_empty())
                .map(|&(part, note)| TabSyllable { text: part.into(), start: notes[note].start })
                .collect();
            words.push(TabWord { text, start: notes[parts[0].1].start, end: notes[note].end, syllables });
        }
        parts.clear();
    }
    words
}

/// How a bar is repeated.
#[derive(Default)]
struct Repeat {
    starts: bool,
    /// The times the section that ends at it is played. 0: none ends there.
    plays: usize,
    /// The times through its section it's played on, as an alternate ending. Empty: every time.
    endings: Vec<usize>,
}

/// The bars in the order they're played. A section that ends without a start begins after the one before.
fn played(bars: &[Repeat]) -> Result<Vec<usize>, Unusable> {
    let (mut order, mut start, mut time, mut bar) = (Vec::new(), 0, 1, 0);
    while let Some(Repeat { starts, plays, endings }) = bars.get(bar) {
        if *starts && bar != start {
            (start, time) = (bar, 1);
        }
        if !endings.is_empty() && !endings.contains(&time) {
            bar += 1;
            continue;
        }
        if order.len() > 50 * bars.len() {
            return Err(unusable("its repeats never end"));
        }
        order.push(bar);
        if time < *plays {
            (time, bar) = (time + 1, start);
            continue;
        }
        if *plays > 0 || !endings.is_empty() && bars.get(bar + 1).is_none_or(|next| next.endings.is_empty()) {
            // the section is over
            (start, time) = (bar + 1, 1);
        }
        bar += 1;
    }
    Ok(order)
}
