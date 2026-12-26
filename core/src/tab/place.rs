//! Finds which of a tab's tracks is the voice, and lays it over the song's recording: a tab doesn't say which it is, nor when the
//! recording starts, nor always its key (a song played with a capo is often written as fingered, voice and all) or its exact tempo.

use super::{TabNote, Track, Unusable, unusable};
use crate::{
    follow::HOP,
    lines::{TabSyllable, TabWord},
    melody::Note,
    rating::{hundredths, median},
    sound::floats,
};
use realfft::{ComplexToReal, RealFftPlanner, RealToComplex, num_complex::Complex};
use regex_lite::RegexBuilder;
use std::{collections::HashSet, ops::Range, sync::Arc};

const GRID: f64 = 0.02; // seconds: tracks are laid over the melody heard this finely
const MOST_SHIFT: f64 = 30.0; // seconds: how far from the tab's start the recording's may be, either way
const SLOWEST: f64 = 0.95; // the recording against the tab's tempo, from this…
const FASTEST: f64 = 1.0501; // …to this…
const EACH: f64 = 0.002; // …this much apart…
const FINER: f64 = 0.0002; // …then this much, around the best
const FEWEST_NOTES: usize = 20; // of a melody
const LEAST_SHARE: f64 = 0.2; // of a track's notes on the singer's, for it to be the voice (other tracks: 0.21 at most)
// How far the voice's best fit stands out from its others (every key and moment), in standard deviations: 10 to 16
// on 3 songs, where other tracks got 6.6 at most (a synth doubling the voice). A voice whose share is low, as where a
// tab writes the upper of two stacked voices and the lower is heard, still stands out.
const LEAST_PROMINENCE: f64 = 8.0;
// Two tracks that fall on the singer's for nearly as long as each other (this share of the longer, or more) can't
// be told apart by the recording: a backing voice doubling the voice fell on it 31.4 s, the voice 32.4 s. Their
// names do it then: Songsterr names them "Lead Vocals" and "Backing Vocals".
const CLOSE: f64 = 0.85;
const LEAD: &str = r"\b(lead|main)\W*vocal|\bvocals?\W*\(?(lead|main)\b";
const BACKING: &str = r"\b(backing|back|harmony|choir|additional|doubled?)\W*vocal|\bvocals?\W*\(?(backing|harmony|doubled?)\b|\bbvs?\b";
const OCTAVE: usize = 12;
const A4: i32 = 69; // its MIDI number

/// A tab's track laid over a recording.
#[derive(Clone, Debug, uniffi::Record)]
pub struct Placed {
    pub track: String,
    pub notes: Vec<Note>,
    /// Of the time its notes sound, how much is on the note the recording's singer sings then.
    pub share: f64,
    /// How many semitones the tab is written under the recording (over: negative): a capo's worth, usually.
    pub key: i32,
    /// Another track that fit nearly as well.
    pub close: Option<String>,
    /// All the tab's tracks that could be one.
    pub tracks: Vec<String>,
    pub words: Option<Vec<TabWord>>,
}

/// The voice, laid over the recording whose singer's melody is `contour` (as follow() takes it): in time with it, in its key, and in
/// the octave nearest the singer's. Of the tracks whose notes fall on the singer's, clearly more in one place than any other, it's
/// the one that does so for longest: a backing voice of a few notes may fall on them as often, by chance, but not as long.
/// `named`: only the tracks with that in their name. None if no track fits.
#[uniffi::export]
pub fn place(tracks: Vec<Track>, contour: &[u8], named: Option<String>) -> Result<Option<Placed>, Unusable> {
    let mut seen = HashSet::new();
    let names = tracks.iter().filter(|track| track.notes.len() >= FEWEST_NOTES && seen.insert(&track.name)).map(|track| track.name.clone()).collect();
    let mut melodies = asked(&tracks, named)?;
    melodies.retain(|track| track.notes.len() >= FEWEST_NOTES);
    let sung: Vec<f64> = floats(contour).into_iter().map(f64::from).collect();
    let Some(over) = Recording::new(&sung, &melodies) else { return Ok(None) };
    let mut fits: Vec<Fit> = std::thread::scope(|scope| {
        let found: Vec<_> = melodies
            .iter()
            .map(|&track| {
                let over = &over;
                scope.spawn(move || over.fit(track))
            })
            .collect();
        found.into_iter().filter_map(|fit| fit.join().expect("it doesn't fail")).collect()
    });
    fits.sort_by(|a, b| b.long.total_cmp(&a.long));
    fits.truncate(fits.iter().take_while(|fit| fit.long >= CLOSE * fits[0].long).count());
    let Some(best) = fits.iter().min_by_key(|fit| role(&fit.track.name)) else { return Ok(None) }; // the longest, of a role
    let voice: Vec<f64> = sung.iter().copied().filter(|p| !p.is_nan()).collect();
    let written: Vec<f64> = best.track.notes.iter().map(|note| f64::from(note.pitch - A4) + best.key as f64).collect();
    let moved = best.key as i32 + OCTAVE as i32 * ((median(&voice) - median(&written)) / OCTAVE as f64).round_ties_even() as i32;
    let at = |seconds: f64| hundredths(seconds * best.stretch + best.shift);
    let word = |word: &TabWord| TabWord {
        text: word.text.clone(),
        start: at(word.start),
        end: at(word.end),
        syllables: word.syllables.iter().map(|part| TabSyllable { text: part.text.clone(), start: at(part.start) }).collect(),
    };
    Ok(Some(Placed {
        track: best.track.name.clone(),
        notes: best.track.notes.iter().map(|note| Note { start: at(note.start), end: at(note.end), pitch: (note.pitch - A4 + moved) as f32 }).collect(),
        share: best.share,
        key: (best.key as i32 + 6) % 12 - 6,
        close: fits.iter().find(|fit| !std::ptr::eq(fit.track, best.track)).map(|fit| fit.track.name.clone()),
        tracks: names,
        words: best.track.words.as_ref().map(|words| words.iter().map(word).collect()),
    }))
}

/// Those with that name, or else with that in their name.
fn asked(tracks: &[Track], named: Option<String>) -> Result<Vec<&Track>, Unusable> {
    let Some(named) = named.filter(|name| !name.is_empty()) else { return Ok(tracks.iter().collect()) };
    let wanted = named.to_lowercase();
    let mut found: Vec<&Track> = tracks.iter().filter(|track| track.name.to_lowercase() == wanted).collect();
    if found.is_empty() {
        found = tracks.iter().filter(|track| track.name.to_lowercase().contains(&wanted)).collect();
    }
    if found.is_empty() {
        let all: Vec<String> = tracks.iter().map(|track| format!("“{}”", track.name)).collect();
        return Err(unusable(format!("none of its tracks is named “{named}”; they are {}", all.join(", "))));
    }
    Ok(found)
}

/// How likely a track's name says it's the voice: 0 a lead vocal, 1 nothing either way, 2 a backing vocal.
fn role(name: &str) -> u8 {
    let says = |pattern: &str| RegexBuilder::new(pattern).case_insensitive(true).build().expect("it's written right").is_match(name);
    if says(LEAD) {
        0
    } else if says(BACKING) {
        2
    } else {
        1
    }
}

/// Where a track falls best on what's sung.
struct Fit<'a> {
    track: &'a Track,
    share: f64,
    long: f64, // seconds on the singer's notes
    shift: f64,
    key: usize,
    stretch: f64,
}

type Spectrum = Vec<Complex<f32>>;

/// For each of the 12 notes, when it's sung in the recording, as its Fourier transform.
struct Recording {
    size: usize,
    there: Arc<dyn RealToComplex<f32>>,
    back: Arc<dyn ComplexToReal<f32>>,
    notes: Vec<Spectrum>,
}

impl Recording {
    /// None if nothing is sung, or no track is a melody.
    fn new(sung: &[f64], melodies: &[&Track]) -> Option<Self> {
        let longest = melodies.iter().filter_map(|track| track.notes.last()).map(|note| note.end).reduce(f64::max)? * FASTEST;
        let moments = (sung.len() as f64 * HOP / GRID) as usize;
        let size = ((longest / GRID) as usize + 2 + moments).max(2 * reach() as usize + 2).next_power_of_two();
        let mut planner = RealFftPlanner::<f32>::new();
        let (there, back) = (planner.plan_fft_forward(size), planner.plan_fft_inverse(size));
        let mut when = vec![vec![0f32; size]; OCTAVE];
        let mut any = false;
        for moment in 0..moments {
            let pitch = sung[((moment as f64 * GRID / HOP) as usize).min(sung.len() - 1)];
            if !pitch.is_nan() {
                when[(pitch.round_ties_even() as i32).rem_euclid(OCTAVE as i32) as usize][moment] = 1.0;
                any = true;
            }
        }
        let notes = when.iter_mut().map(|when| transform(&*there, when)).collect();
        any.then_some(Self { size, there, back, notes })
    }

    fn fit<'a>(&self, track: &'a Track) -> Option<Fit<'a>> {
        let mut best: Option<Fit> = None;
        let mut take = |stretch: f64, keys: Range<usize>| {
            let (share, shift, key) = self.over(&track.notes, stretch, keys);
            if best.as_ref().is_none_or(|best| share > best.share) {
                best = Some(Fit { track, share, long: 0.0, shift, key, stretch });
            }
            best.as_ref().map_or((stretch, key), |best| (best.stretch, best.key))
        };
        let mut rough = (1.0, 0);
        for stretch in steps(SLOWEST, FASTEST, EACH) {
            rough = take(stretch, 0..OCTAVE);
        }
        for stretch in steps(rough.0 - EACH, rough.0 + EACH, FINER) {
            take(stretch, rough.1..rough.1 + 1);
        }
        let mut best = best?;
        best.long = best.share * track.notes.iter().map(|note| note.end - note.start).sum::<f64>() * best.stretch;
        (best.share >= LEAST_SHARE && self.prominence(&track.notes, best.stretch) >= LEAST_PROMINENCE).then_some(best)
    }

    /// Where the notes, played `stretch` times as slowly, best fall on the singer's, and moved up by how many semitones (of
    /// `keys`): the share of the time they sound that's on the singer's note, the seconds to move them by, and the semitones.
    fn over(&self, notes: &[TabNote], stretch: f64, keys: Range<usize>) -> (f64, f64, usize) {
        let written = self.written(notes, stretch);
        let (mut top, mut shift, mut best) = (-1.0, 0.0, 0);
        for key in keys {
            let together = self.together(&written, key);
            let (at, &most) = together.iter().enumerate().rev().max_by(|a, b| a.1.total_cmp(b.1)).expect("there are shifts to try");
            if most > top {
                // A singer is silent at the edges of a note (a consonant, a breath), so the notes fall on theirs just
                // as well a little earlier or later: the middle of where they fall best.
                let around = |i: usize| (shift_of(i) - shift_of(at)).abs() as f64 <= 0.3 / GRID;
                let as_well: Vec<f64> = (0..together.len()).filter(|&i| together[i] == most && around(i)).map(|i| shift_of(i) as f64).collect();
                (top, shift, best) = (most, median(&as_well) * GRID, key);
            }
        }
        let sounding: usize = notes.iter().map(|note| on_grid(note.end, stretch) - on_grid(note.start, stretch)).sum();
        (f64::from(top) / sounding.max(1) as f64, shift, best)
    }

    /// How far the notes' best fit on the singer's stands above their fits in every key and moved by every shift, in standard
    /// deviations.
    fn prominence(&self, notes: &[TabNote], stretch: f64) -> f64 {
        let written = self.written(notes, stretch);
        let all: Vec<f64> = (0..OCTAVE).flat_map(|key| self.together(&written, key)).map(f64::from).collect();
        let mean = all.iter().sum::<f64>() / all.len() as f64;
        let spread = (all.iter().map(|x| (x - mean).powi(2)).sum::<f64>() / all.len() as f64).sqrt();
        if spread > 0.0 { (all.iter().copied().fold(f64::MIN, f64::max) - mean) / spread } else { 0.0 }
    }

    /// For each of the 12 notes, when it's written.
    fn written(&self, notes: &[TabNote], stretch: f64) -> Vec<Spectrum> {
        let mut when = vec![vec![0f32; self.size]; OCTAVE];
        for note in notes {
            when[(note.pitch - A4).rem_euclid(OCTAVE as i32) as usize][on_grid(note.start, stretch)..on_grid(note.end, stretch)].fill(1.0);
        }
        when.iter_mut().map(|when| transform(&*self.there, when)).collect()
    }

    /// For each shift, how long the written notes and the ones sung are the same, moved up `key` semitones: a correlation, note by
    /// note. In moments of the grid, so whole numbers, but for rounding.
    fn together(&self, written: &[Spectrum], key: usize) -> Vec<f32> {
        let mut sum = vec![Complex::default(); self.size / 2 + 1];
        for (note, written) in written.iter().enumerate() {
            for (sum, (sung, written)) in sum.iter_mut().zip(self.notes[(note + key) % OCTAVE].iter().zip(written)) {
                *sum += sung * written.conj();
            }
        }
        (sum[0].im, sum[self.size / 2].im) = (0.0, 0.0);
        let mut all = self.back.make_output_vec();
        self.back.process(&mut sum, &mut all).expect("both are the size it was made for");
        let at = |i: usize| shift_of(i).rem_euclid(self.size as i64) as usize;
        (0..=2 * reach() as usize).map(|i| (all[at(i)] / self.size as f32).round()).collect()
    }
}

fn transform(there: &dyn RealToComplex<f32>, when: &mut [f32]) -> Spectrum {
    let mut spectrum = there.make_output_vec();
    there.process(when, &mut spectrum).expect("both are the size it was made for");
    spectrum
}

fn on_grid(seconds: f64, stretch: f64) -> usize {
    (seconds * stretch / GRID) as usize
}

fn reach() -> i64 {
    (MOST_SHIFT / GRID) as i64
}

/// The shifts tried, in moments of the grid: later ones first, from none.
fn shift_of(i: usize) -> i64 {
    let i = i as i64;
    if i <= reach() { i } else { i - 2 * reach() - 1 }
}

fn steps(from: f64, to: f64, each: f64) -> impl Iterator<Item = f64> {
    (0..((to - from) / each).ceil() as usize).map(move |i| from + i as f64 * each)
}
