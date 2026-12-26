//! Listening to a take, as zong's filing.py does, or to a song's original: the voice is told from the instrument, the pitch and the lyrics are read, then
//! it's measured. The three neural networks that takes are run by the app, which is given what each needs, a piece at a time
//! (32-bit floats, as bytes), and gives back what it answers.

use crate::{
    chords::chords,
    compare::{Heard, HeardWord},
    follow::contour,
    instrument::Instrument,
    live::peak,
    lyrics::{Said, spoken},
    mel::{BANDS, HOP as MOMENT, Mel, RATE as VOICE_RATE},
    melody::Note,
    rating::{self, HOP, median, own_tuning, stretches},
    sound::{Resampler, bytes, floats},
    wav::{Failed, Wav, mixed, samples, sides},
};
use std::{f32::consts::FRAC_1_SQRT_2, sync::Mutex};

const RATE: usize = 44_100;
const PIECE: usize = 343_980; // samples the separation takes at once…
const STRIDE: usize = PIECE / 4 * 3; // …and from one piece to the next
const PARTS: usize = 4; // drums, bass, other, voice; each in stereo
const MOMENTS: usize = 6144; // the pitch is read at once: a minute, as what comes before and after counts…
const MARGIN: usize = 256; // …so those at either end are read again with the next ones
const SURE: f32 = 0.5; // of a voice
const SUNG: f64 = 0.1; // seconds a note is held to be compared with the melody's
const PITCHES: usize = 360;

#[derive(uniffi::Object)]
pub struct Listening {
    playing: Playing,
    sides: Vec<Vec<f32>>, // the part that's played: the left and the right, or one for both
    middle: f32,
    wide: f32,
    voice: Mutex<Vec<f32>>,
    instrument: Mutex<Vec<f32>>,
    pitch: Mutex<Vec<(f64, f32)>>, // moment by moment, in cents from A440, and how sure it is
}

/// What a take is, once listened to.
#[derive(Clone, uniffi::Record)]
pub struct Listened {
    /// The part of the recording it is: every time in it counts from its start.
    pub playing: Playing,
    pub heard: Heard,
    pub pitch: Option<rating::Pitch>,
    pub tempo: Option<f64>,
}

/// When the playing starts and ends in a recording, in seconds. None if it's silent.
#[derive(Clone, Copy, uniffi::Record)]
pub struct Playing {
    pub start: f64,
    pub end: f64,
}

#[uniffi::export]
impl Listening {
    #[uniffi::constructor]
    pub fn to(path: &str, playing: Playing) -> Result<Self, Failed> {
        let (mut sides, rate) = sides(path)?;
        let at = |seconds: f64, side: &[f32]| ((seconds * rate as f64) as usize).min(side.len());
        let resampler = Resampler::new(rate, RATE);
        for side in &mut sides {
            *side = resampler.apply(&side[at(playing.start, side)..at(playing.end, side)]);
        }
        if let [sound] = sides.as_mut_slice() {
            sound.iter_mut().for_each(|x| *x *= FRAC_1_SQRT_2); // as ffmpeg makes stereo of it on the Mac
        }
        let sound = mixed(sides.clone());
        let middle = sound.iter().map(|&x| f64::from(x)).sum::<f64>() / sound.len().max(1) as f64;
        let wide = (sound.iter().map(|&x| (f64::from(x) - middle).powi(2)).sum::<f64>() / sound.len().saturating_sub(1).max(1) as f64).sqrt() + 1e-8;
        let nothing = || Mutex::new(vec![0.0; sound.len()]);
        Ok(Self { playing, voice: nothing(), instrument: nothing(), pitch: Mutex::default(), middle: middle as f32, wide: wide as f32, sides })
    }

    /// How long it is.
    pub fn seconds(&self) -> f64 {
        self.long() as f64 / RATE as f64
    }

    /// How many pieces its voice is separated in.
    pub fn pieces(&self) -> u32 {
        self.long().div_ceil(STRIDE) as u32
    }

    /// One of them, in stereo.
    pub fn piece(&self, index: u32) -> Vec<u8> {
        let (from, _, before) = self.place(index);
        let side = |sound: &Vec<f32>| -> Vec<u8> {
            (0..PIECE)
                .flat_map(|i| {
                    let sample = (from + i).checked_sub(before).and_then(|at| sound.get(at));
                    sample.map_or(0.0, |x| (x - self.middle) / self.wide).to_le_bytes()
                })
                .collect()
        };
        let mut both = side(&self.sides[0]);
        match self.sides.get(1) {
            Some(right) => both.extend(side(right)),
            None => both.extend_from_within(..),
        }
        both
    }

    /// Takes in what came of it.
    pub fn separated(&self, index: u32, parts: &[u8]) {
        let (from, long, before) = self.place(index);
        let (mut voice, mut instrument) = (self.voice.lock().unwrap(), self.instrument.lock().unwrap());
        let value = |i: usize| f32::from_le_bytes(std::array::from_fn(|k| parts[4 * i + k]));
        // Pieces overlap: each counts the most in its middle.
        let weight = |index: usize, at: usize| at.checked_sub(index * STRIDE).filter(|i| *i < PIECE).map_or(0.0, |i| (i + 1).min(PIECE - i) as f32);
        for i in 0..long {
            let at = from + i;
            let all: f32 = (0..self.pieces() as usize).skip((index as usize).saturating_sub(1)).take(3).map(|piece| weight(piece, at)).sum();
            let share = weight(index as usize, at) / all;
            let part = |part: usize| (value((2 * part) * PIECE + before + i) + value((2 * part + 1) * PIECE + before + i)) / 2.0 * self.wide + self.middle;
            voice[at] += share * part(PARTS - 1);
            instrument[at] += share * (0..PARTS - 1).map(part).sum::<f32>();
        }
    }

    /// The voice alone, for the lyrics to be read in: 16,000 samples a second.
    pub fn voice(&self) -> Vec<u8> {
        let voice = Resampler::new(RATE, VOICE_RATE).apply(&self.voice.lock().unwrap());
        voice.iter().flat_map(|x| x.to_le_bytes()).collect()
    }

    /// What to give the pitch tracker, one picture after the other: 128 bands, each 6144 moments long.
    pub fn pictures(&self) -> Vec<Vec<u8>> {
        let sound = Resampler::new(RATE, VOICE_RATE).apply(&mixed(self.sides.clone()));
        let (picture, long) = Mel::new().of(&sound);
        let moments = sound.len() / MOMENT + 1;
        (0..moments.saturating_sub(2 * MARGIN).max(1))
            .step_by(MOMENTS - 2 * MARGIN)
            .map(|first| {
                (0..BANDS)
                    .flat_map(|band| (first..first + MOMENTS).map(move |at| (band, at)))
                    .flat_map(|(band, at)| (if at < long { picture[band * long + at] } else { 0.0 }).to_le_bytes())
                    .collect()
            })
            .collect()
    }

    /// Takes in what it answers to the next of them: how likely each pitch is, moment by moment.
    pub fn read(&self, salience: &[u8]) {
        let salience = floats(salience);
        let mut pitch = self.pitch.lock().unwrap();
        let moments = (self.long() * VOICE_RATE).div_ceil(RATE) / MOMENT + 1;
        let known = if pitch.is_empty() { 0 } else { MARGIN }; // read with the last ones
        let last = pitch.len() - known + MOMENTS >= moments;
        let count = if last { moments - pitch.len() } else { MOMENTS - MARGIN - known };
        pitch.extend(salience.chunks_exact(PITCHES).skip(known).take(count).map(|likely| {
            let (cents, sure) = peak(likely);
            (cents - 1200.0 * 44f64.log2(), sure)
        }));
    }

    /// What it all makes, with what Whisper `said` of the voice.
    pub fn finish(&self, said: &[u8]) -> Listened {
        let (cents, sure): (Vec<f64>, Vec<f32>) = self.pitch.lock().unwrap().iter().copied().unzip();
        let voiced: Vec<bool> = sure.iter().map(|sure| *sure > SURE).collect();
        let instrument = Instrument::of(&self.instrument.lock().unwrap(), RATE);
        let tuning = instrument.tuning();
        Listened {
            playing: self.playing,
            pitch: rating::pitch(&cents, &voiced, tuning),
            tempo: instrument.tempo_spread(),
            heard: heard(&instrument, tuning, &cents, &voiced, spoken(said)),
        }
    }

    /// The voice's pitch all through, as melodies are kept: every fiftieth of a second (contour()).
    pub fn contour(&self) -> Vec<u8> {
        let (cents, voiced): (Vec<f64>, Vec<bool>) = self.pitch.lock().unwrap().iter().map(|(cents, sure)| (*cents, *sure > SURE)).unzip();
        contour(&cents, &voiced)
    }

    /// Writes one of its parts in a new WAV, of so many samples a second: its voice alone, or all the rest.
    pub fn write(&self, voice: bool, path: &str, rate: u32) -> Result<(), Failed> {
        let wav = Wav::create(path, rate)?;
        wav.write(&Resampler::new(RATE, rate as usize).apply(&if voice { &self.voice } else { &self.instrument }.lock().unwrap()))?;
        wav.finish()
    }
}

/// What's kept of a take to compare its melody, or of an original: the notes held, and the chords under each word. `tuning` is the
/// instrument's (None if there isn't one), and `cents` the voice's pitch from A440 every hundredth of a second, when it's `voiced`.
#[uniffi::export]
pub fn heard(instrument: &Instrument, tuning: Option<f64>, cents: &[f64], voiced: &[bool], lines: Vec<Said>) -> Heard {
    let held = stretches(cents, voiced, SUNG);
    let pitches: Vec<f64> = held.iter().map(|(from, to)| median(&cents[*from..*to])).collect();
    let from = tuning.unwrap_or_else(|| if pitches.is_empty() { 0.0 } else { own_tuning(&pitches) });
    let notes = held.iter().zip(&pitches).map(|((start, end), pitch)| Note {
        start: *start as f64 * HOP,
        end: *end as f64 * HOP,
        pitch: ((pitch - from) / 100.0) as f32,
    });
    let at = |seconds: f64| (seconds * 100.0).round() / 100.0;
    let words: Vec<HeardWord> = lines
        .iter()
        .enumerate()
        .flat_map(|(line, said)| {
            said.words.iter().map(move |word| HeardWord { text: word.text.clone(), start: at(word.start), end: at(word.end), line: line as u32 })
        })
        .collect();
    Heard {
        notes: notes.collect(),
        chords: tuning.map(|tuning| bytes(&chords(&instrument.sound, tuning, &words).concat())),
        lines: lines.into_iter().map(|line| line.text).collect(),
        words,
    }
}

impl Listening {
    fn long(&self) -> usize {
        self.sides[0].len()
    }

    /// Where a piece starts, how long it is, and how much comes before it when it's too short to be given alone.
    fn place(&self, index: u32) -> (usize, usize, usize) {
        let from = index as usize * STRIDE;
        let long = (self.long() - from).min(PIECE);
        (from, long, (PIECE - long) / 2)
    }
}

/// The part of a recording that's played, or None if it's silent.
#[uniffi::export]
pub fn playing(path: &str) -> Result<Option<Playing>, Failed> {
    let (samples, rate) = samples(path)?;
    Ok(played(&samples, rate))
}

/// The same, of samples: 32-bit floats, as bytes.
#[uniffi::export]
pub fn playing_in(samples: &[u8], rate: u32) -> Option<Playing> {
    played(&floats(samples), rate as usize)
}

/// Within 30 dB of its loud parts, and so is most of the half second around it: key clicks don't count.
fn played(samples: &[f32], rate: usize) -> Option<Playing> {
    const FRAMES: usize = 20; // a second
    const AROUND: f64 = 1.5; // seconds kept before and after
    let loud: Vec<f64> = samples
        .chunks_exact(rate / FRAMES)
        .map(|frame| 10.0 * (frame.iter().map(|&x| f64::from(x).powi(2)).sum::<f64>() / frame.len() as f64 + 1e-12).log10())
        .collect();
    let mut sorted = loud.clone();
    sorted.sort_by(f64::total_cmp);
    let at = 0.95 * sorted.len().checked_sub(1)? as f64;
    let (below, above) = (sorted[at as usize], sorted[at.ceil() as usize]);
    let least = (below + (above - below) * at.fract() - 30.0).max(-55.0);
    let sustained = |i: usize| loud[i.saturating_sub(5)..(i + 5).min(loud.len())].iter().filter(|x| **x > least).count() >= 6;
    let (first, last) = ((0..loud.len()).find(|&i| sustained(i))?, (0..loud.len()).rfind(|&i| sustained(i))?);
    let at = |frame: usize| frame as f64 / FRAMES as f64;
    Some(Playing { start: (at(first) - AROUND).max(0.0), end: (at(last + 1) + AROUND).min(samples.len() as f64 / rate as f64) })
}
