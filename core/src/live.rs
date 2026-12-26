//! Your pitch as you sing (along.py says how it was chosen): each hundredth of a second is read once, a little after it. The
//! tracker itself is a neural network the app runs, between look() and read().

use crate::{
    mel::{Mel, RATE},
    sound::{Resampler, bytes, floats, level},
};
use std::{collections::VecDeque, sync::Mutex};

const WINDOW_SECONDS: f64 = 0.5; // of the latest sound given to the tracker each time
const LAG_SECONDS: f64 = 0.12; // a moment is read once this much has been heard after it
const MIN_SECONDS: f64 = 0.2; // heard before the first reading
const FAINT: f32 = 0.2; // how sure the tracker must be of a voice
const PITCHES: usize = 360; // it tells apart, 20 cents from one to the next…
const LOWEST_CENTS: f64 = 1997.379408437619; // …from this far over 10 Hz

/// What the tracker is to be given: 128 bands, each `moments` long, in 32-bit floats, as bytes.
#[derive(uniffi::Record)]
pub struct Window {
    pub picture: Vec<u8>,
    pub moments: u32,
}

/// A moment read.
#[derive(Clone, Copy, Debug, uniffi::Record)]
pub struct Reading {
    /// Seconds since the first sample heard.
    pub at: f64,
    /// In semitones from A440. None: no voice.
    pub pitch: Option<f32>,
    /// From 0 to 1.
    pub sure: f32,
}

#[derive(uniffi::Object)]
pub struct Live {
    rate: usize,
    resampler: Resampler,
    mel: Mel,
    heard: Mutex<Heard>,
}

#[derive(Default)]
struct Heard {
    latest: VecDeque<f32>,
    count: usize,                   // samples so far
    next: usize,                    // the next hundredth of a second to read
    looked: Option<(usize, usize)>, // what the tracker was given: from which hundredth, and the last to read
}

#[uniffi::export]
impl Live {
    #[uniffi::constructor]
    pub fn new(rate: u32) -> Self {
        let rate = rate as usize;
        Self { rate, resampler: Resampler::new(rate, RATE), mel: Mel::new(), heard: Mutex::default() }
    }

    /// Takes in what was just heard: samples in 32-bit floats, as bytes.
    pub fn hear(&self, samples: &[u8]) {
        let samples = floats(samples);
        let mut heard = self.heard.lock().unwrap();
        heard.count += samples.len();
        heard.latest.extend(samples);
        let spare = heard.latest.len().saturating_sub(((WINDOW_SECONDS + 0.02) * self.rate as f64) as usize);
        heard.latest.drain(..spare);
    }

    /// What to give the tracker to read the latest moments. None if there's none to read yet.
    pub fn look(&self) -> Option<Window> {
        let mut heard = self.heard.lock().unwrap();
        let last = ((heard.count as f64 / self.rate as f64 - LAG_SECONDS) * 100.0) as i64;
        let begin = heard.count - heard.latest.len();
        let first = (begin * 100).div_ceil(self.rate); // the first hundredth that starts in what's kept
        let skipped = (first as f64 * self.rate as f64 / 100.0).round() as usize - begin;
        let kept = heard.latest.len().saturating_sub(skipped);
        if last < heard.next.max(first) as i64 || (kept as f64) < MIN_SECONDS * self.rate as f64 {
            return None;
        }
        let window: Vec<f32> = heard.latest.iter().skip(skipped).copied().collect();
        if window.iter().all(|x| x.abs() < 1e-5) {
            return None; // the microphone is off
        }
        heard.looked = Some((first, last as usize));
        drop(heard);
        let mut sound = self.resampler.apply(&window);
        level(&mut sound);
        let (picture, moments) = self.mel.of(&sound);
        Some(Window { picture: bytes(&picture), moments: moments as u32 })
    }

    /// The moments now read, from the tracker's answer: as peaks() takes it.
    pub fn read(&self, salience: &[u8]) -> Vec<Reading> {
        let mut heard = self.heard.lock().unwrap();
        let Some((first, last)) = heard.looked.take() else { return Vec::new() };
        let from = heard.next.max(first);
        heard.next = last + 1;
        let salience = floats(salience);
        let moments = salience.chunks_exact(PITCHES).skip(from - first);
        (from..=last)
            .zip(moments)
            .map(|(moment, likely)| {
                let (cents, sure) = peak(likely);
                let pitch = (sure >= FAINT).then(|| ((cents - 1200.0 * 44f64.log2()) / 100.0) as f32);
                Reading { at: moment as f64 / 100.0, pitch, sure }
            })
            .collect()
    }
}

/// What the tracker is to be given to read a whole sound: samples at 16 kHz, in 32-bit floats, as bytes.
#[uniffi::export]
pub fn picture(samples: &[u8]) -> Window {
    let (picture, moments) = Mel::new().of(&floats(samples));
    Window { picture: bytes(&picture), moments: moments as u32 }
}

/// The pitch, moment by moment: in cents from A440, and how sure the tracker is of it, from 0 to 1.
#[derive(Clone, uniffi::Record)]
pub struct Peaks {
    pub cents: Vec<f64>,
    pub sure: Vec<f32>,
}

/// What the tracker's answer says: how likely each pitch is, moment by moment, in 32-bit floats, as bytes.
#[uniffi::export]
pub fn peaks(salience: &[u8]) -> Peaks {
    let (cents, sure) = floats(salience).chunks_exact(PITCHES).map(peak).map(|(cents, sure)| (cents - 1200.0 * 44f64.log2(), sure)).unzip();
    Peaks { cents, sure }
}

/// The likeliest pitch, in cents over 10 Hz (weighed with those around it), and how likely it is.
pub fn peak(likely: &[f32]) -> (f64, f32) {
    let (top, sure) = likely.iter().copied().enumerate().fold((0, f32::MIN), |best, next| if next.1 > best.1 { next } else { best });
    let (mut sum, mut total) = (0.0, 0.0);
    for step in -4..=4 {
        let bin = (top as i32 + step).clamp(0, PITCHES as i32 - 1) as usize;
        let weight = f64::from(likely[bin]);
        sum += weight * (20.0 * bin as f64 + LOWEST_CENTS);
        total += weight;
    }
    (sum / total.max(1e-9), sure)
}
