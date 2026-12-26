//! How a song's melody goes, and what you sing against it (shared/picture.js on the Mac).

const NOTE_REACH: f64 = 0.1; // what you sing is set against a tab's note that starts or ends this close…
const SUNG_REACH: f64 = 0.25; // …or against the nearest moment its singer sings, this close
const ON_NOTE: f32 = 0.5; // semitones

// Your headphones' delay (Melody::delay()).
const DELAYS: std::ops::RangeInclusive<i32> = -10..=60; // hundredths of a second it's looked for among
const ENOUGH: usize = 800; // moments sung, for it to be told
const PLAIN: f64 = 0.45; // this much of them must then be on the melody…
const CLEARER: f64 = 0.12; // …and this much more than at the usual delay (the middle one of all)

/// A note of a melody written in a tab.
#[derive(Clone, Copy, Debug, uniffi::Record)]
pub struct Note {
    pub start: f64,
    pub end: f64,
    /// In semitones from A440.
    pub pitch: f32,
}

/// A moment you sang.
#[derive(Clone, Copy, uniffi::Record)]
pub struct Sung {
    /// When in the song.
    pub at: f64,
    pub pitch: f32,
}

#[derive(uniffi::Object)]
pub struct Melody {
    notes: Vec<Note>,
    hop: f64,
    contour: Vec<Option<f32>>,
}

#[uniffi::export]
impl Melody {
    /// `notes`: as a tab writes them, if there's one. `contour`: the singer's pitch, every `hop` seconds.
    #[uniffi::constructor]
    pub fn new(notes: Vec<Note>, hop: f64, contour: Vec<Option<f32>>) -> Self {
        Self { notes, hop, contour }
    }

    /// How far what you sang is from the melody, in the octave nearest to it. None where there's no melody.
    pub fn off(&self, sung: Sung) -> Option<f32> {
        self.near(sung.at).map(|note| (sung.pitch - note + 6.0).rem_euclid(12.0) - 6.0)
    }

    /// How much later than thought (s) you hear the song, told from what you sang: moved back by that, it's on the melody
    /// the most. None if that's not clear.
    pub fn delay(&self, sung: &[Sung]) -> Option<f64> {
        if sung.len() < ENOUGH {
            return None;
        }
        let shares: Vec<f64> = DELAYS
            .map(|delay| {
                let on = sung.iter().filter(|moment| {
                    let moved = Sung { at: moment.at - f64::from(delay) / 100.0, ..**moment };
                    self.off(moved).is_some_and(|off| off.abs() < ON_NOTE)
                });
                on.count() as f64 / sung.len() as f64
            })
            .collect();
        // The top is flat, as notes last: the middle of it, not its first moment.
        let most = shares.iter().copied().fold(0.0, f64::max);
        let mut sorted = shares.clone();
        sorted.sort_by(f64::total_cmp);
        if most < PLAIN || most - sorted[sorted.len() / 2] < CLEARER {
            return None;
        }
        let top: Vec<usize> = (0..shares.len()).filter(|&i| shares[i] > most - 0.02).collect();
        let (first, last) = (top[0], top[top.len() - 1]);
        if last - first > 20 {
            return None; // as good over a fifth of a second: it isn't told by this
        }
        Some((f64::from(*DELAYS.start()) + (first + last) as f64 / 2.0) / 100.0)
    }
}

impl Melody {
    fn near(&self, at: f64) -> Option<f32> {
        if !self.notes.is_empty() {
            let from = self.notes.partition_point(|note| note.end < at - NOTE_REACH);
            return self.notes[from..]
                .iter()
                .take_while(|note| note.start <= at + NOTE_REACH)
                .map(|note| ((note.start - at).max(at - note.end).max(0.0), note.pitch))
                .filter(|(away, _)| *away < NOTE_REACH)
                .min_by(|a, b| a.0.total_cmp(&b.0))
                .map(|(_, pitch)| pitch);
        }
        let middle = (at / self.hop).round() as i64;
        (0..=(SUNG_REACH / self.hop).round() as i64)
            .flat_map(|away| [middle - away, middle + away])
            .find_map(|i| usize::try_from(i).ok().and_then(|i| self.contour.get(i).copied().flatten()))
    }
}
