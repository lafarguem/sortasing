//! Tuning a guitar (tuner.py says how and why): which string of the tuning is ringing, and how
//! far from it.

use crate::sound::floats;
use realfft::{RealFftPlanner, num_complex::Complex};

const LOWEST_HZ: f64 = 55.0;
const HIGHEST_HZ: f64 = 700.0;
const WINDOW_SECONDS: f64 = 0.25; // of sound for one reading
const LISTEN_SECONDS: f64 = 0.4; // of the latest sound, for three readings
const READINGS: usize = 3;
const BAND: (f64, f64) = (60.0, 1500.0); // Hz: what's listened to
const UNCLEAR: f64 = 0.3; // how unlike itself the sound may be a period later, for a pitch to be read
const AS_CLEAR: f64 = 0.15; // the period is the first lag this near the one it's most like itself at…
const CLEARER: f64 = 0.03; // …unless it's this much more like itself at twice that lag
const SILENCE: f64 = 1e-4;
const IN_TUNE_CENTS: f64 = 5.0;
const NEAR_CENTS: f64 = 15.0;
const NOTES: [&str; 12] = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"];

const TUNINGS: [(&str, &str); 12] = [
    ("Standard", "E2 A2 D3 G3 B3 E4"),
    ("Drop D", "D2 A2 D3 G3 B3 E4"),
    ("Double drop D", "D2 A2 D3 G3 B3 D4"),
    ("DADGAD", "D2 A2 D3 G3 A3 D4"),
    ("Half step down", "E♭2 A♭2 D♭3 G♭3 B♭3 E♭4"),
    ("Whole step down", "D2 G2 C3 F3 A3 D4"),
    ("Drop C", "C2 G2 C3 F3 A3 D4"),
    ("Open D", "D2 A2 D3 F♯3 A3 D4"),
    ("Open E", "E2 B2 E3 G♯3 B3 E4"),
    ("Open G", "D2 G2 D3 G3 B3 D4"),
    ("Open A", "E2 A2 E3 A3 C♯4 E4"),
    ("Open C", "C2 G2 C3 G3 C4 E4"),
];

#[derive(Clone, uniffi::Record)]
pub struct Tuning {
    pub name: String,
    /// The notes of the open strings, from the lowest.
    pub strings: Vec<String>,
    /// The same, in semitones from A440.
    pub notes: Vec<i32>,
}

#[derive(Clone, Copy, uniffi::Record)]
pub struct TunerLimits {
    /// How much of the latest sound tuned() is to be given.
    pub seconds: f64,
    pub in_tune_cents: f64,
    pub near_cents: f64,
}

/// What's heard, against a tuning.
#[derive(Clone, Debug, uniffi::Record)]
pub struct Tuned {
    /// Which of the tuning's strings, from 0: the lowest.
    pub string: u32,
    /// How far over its note you are (sharp); under it (flat) if negative.
    pub cents: f64,
    /// The nearest note to what's heard.
    pub nearest: String,
}

#[uniffi::export]
pub fn tuner_limits() -> TunerLimits {
    TunerLimits { seconds: LISTEN_SECONDS, in_tune_cents: IN_TUNE_CENTS, near_cents: NEAR_CENTS }
}

#[uniffi::export]
pub fn tunings() -> Vec<Tuning> {
    TUNINGS
        .map(|(name, strings)| {
            let strings: Vec<String> = strings.split(' ').map(Into::into).collect();
            Tuning { name: name.into(), notes: strings.iter().map(|note| semitones(note)).collect(), strings }
        })
        .into()
}

/// The string ringing at the end of these samples (32-bit floats, as bytes): `only` that one, or the tuning's nearest. None if none is clear.
#[uniffi::export]
pub fn tuned(samples: &[u8], rate: u32, tuning: &Tuning, only: Option<u32>) -> Option<Tuned> {
    let sounding = heard(&floats(samples), f64::from(rate))?;
    let away = |note: &i32| sounding - f64::from(*note);
    let string = match only {
        Some(string) => string as usize,
        None => (0..tuning.notes.len()).min_by(|&a, &b| away(&tuning.notes[a]).abs().total_cmp(&away(&tuning.notes[b]).abs()))?,
    };
    Some(Tuned { string: string as u32, cents: 100.0 * away(tuning.notes.get(string)?), nearest: name(sounding) })
}

fn name(sounding: f64) -> String {
    let from_c0 = sounding.round() as i32 + 57;
    format!("{}{}", NOTES[from_c0.rem_euclid(12) as usize], from_c0.div_euclid(12))
}

/// A note written like "E2", "F♯3" or "B♭3", in semitones from A440.
fn semitones(note: &str) -> i32 {
    let mut letters = note.chars();
    let from_c = match letters.next() {
        Some('D') => 2,
        Some('E') => 4,
        Some('F') => 5,
        Some('G') => 7,
        Some('A') => 9,
        Some('B') => 11,
        _ => 0,
    };
    let raised = if note.contains('♯') {
        1
    } else if note.contains('♭') {
        -1
    } else {
        0
    };
    let octave = note.chars().last().and_then(|c| c.to_digit(10)).unwrap_or(4) as i32;
    12 * (octave + 1) + from_c + raised - 69
}

/// The middle of three readings of the latest sound, in semitones from A440; None unless two of them found a pitch.
fn heard(samples: &[f32], rate: f64) -> Option<f64> {
    let (window, last) = ((WINDOW_SECONDS * rate) as usize, (LISTEN_SECONDS * rate) as usize);
    let samples = &samples[samples.len().saturating_sub(last)..];
    let step = (last - window) / (READINGS - 1);
    let mut read: Vec<f64> = (0..READINGS)
        .filter_map(|i| samples.len().checked_sub(i * step).filter(|&end| end >= window))
        .filter_map(|end| pitch(&samples[end - window..end], rate))
        .collect();
    read.sort_by(f64::total_cmp);
    middle(&read).map(|hz| 12.0 * (hz / 440.0).log2())
}

/// One misreading, as a string is plucked, doesn't make the needle jump.
fn middle(read: &[f64]) -> Option<f64> {
    match *read {
        [_, middle, _] => Some(middle),
        [one, other] => Some((one + other) / 2.0),
        _ => None,
    }
}

/// The pitch of a string ringing through these samples, in Hz.
fn pitch(samples: &[f32], rate: f64) -> Option<f64> {
    let longest = (rate / LOWEST_HZ) as usize + 2;
    let width = samples.len().checked_sub(longest).filter(|&width| width >= longest)?;
    let mean = samples.iter().map(|&x| f64::from(x)).sum::<f64>() / samples.len() as f64;
    let samples: Vec<f64> = samples.iter().map(|&x| f64::from(x) - mean).collect();
    if (samples.iter().map(|x| x * x).sum::<f64>() / samples.len() as f64).sqrt() < SILENCE {
        return None;
    }
    let samples = through_band(samples, rate);
    let products = products(&samples, width, longest);
    let mut energy = vec![0.0];
    samples.iter().for_each(|x| energy.push(energy[energy.len() - 1] + x * x));
    let loudness: Vec<f64> = (0..=longest).map(|lag| energy[width] + energy[width + lag] - energy[lag]).collect();
    // How unlike the sound is itself, `lag` samples later: for its loudness, and against its average up to that lag.
    let mut unlike: Vec<f64> = loudness.iter().zip(&products).map(|(loud, product)| loud - 2.0 * product).collect();
    let even: Vec<f64> = unlike.iter().zip(&loudness).map(|(u, loud)| u / loud.max(1e-12)).collect();
    let mut sum = 0.0;
    for (lag, value) in unlike.iter_mut().enumerate().skip(1) {
        sum += *value;
        *value *= lag as f64 / sum.max(1e-12);
    }
    unlike[0] = 1.0;
    let lowest_in = |from: usize, to: usize| (from..to).min_by(|&a, &b| unlike[a].total_cmp(&unlike[b]));
    let shortest = ((rate / HIGHEST_HZ) as usize).max(2);
    let lowest = unlike[lowest_in(shortest, longest)?];
    if lowest > UNCLEAR {
        return None;
    }
    let bar = lowest + AS_CLEAR;
    let start = (shortest..longest).find(|&lag| unlike[lag] < bar)?;
    let end = (start..longest).find(|&lag| unlike[lag] >= bar).unwrap_or(longest);
    let mut lag = lowest_in(start, end)?;
    while 2.0 * lag as f64 * 0.97 < longest as f64 {
        let around = lowest_in((2.0 * lag as f64 * 0.97) as usize, longest.min((2.0 * lag as f64 * 1.03) as usize + 2))?;
        if unlike[around] >= unlike[lag] - CLEARER {
            break;
        }
        lag = around;
    }
    if lag <= shortest || lag >= longest - 1 {
        return None;
    }
    Some(rate / (lag as f64 + bottom(&even, lag, longest)))
}

/// Only what a string's first partials are made of.
fn through_band(mut samples: Vec<f64>, rate: f64) -> Vec<f64> {
    let count = samples.len();
    let mut planner = RealFftPlanner::<f64>::new();
    let (there, back) = (planner.plan_fft_forward(count), planner.plan_fft_inverse(count));
    let mut spectrum = there.make_output_vec();
    there.process(&mut samples, &mut spectrum).expect("both are the size it was made for");
    for (bin, value) in spectrum.iter_mut().enumerate() {
        let hz = bin as f64 * rate / count as f64;
        let rise = ((hz - BAND.0 / 2.0) / (BAND.0 / 2.0)).clamp(0.0, 1.0);
        let fall = ((BAND.1 * 1.25 - hz) / (BAND.1 / 4.0)).clamp(0.0, 1.0);
        *value *= rise * fall / count as f64;
    }
    settle(&mut spectrum, count);
    back.process(&mut spectrum, &mut samples).expect("both are the size it was made for");
    samples
}

/// The sum of x[i] · x[i + lag] over the first `width` samples, for each lag up to `longest`.
fn products(samples: &[f64], width: usize, longest: usize) -> Vec<f64> {
    let size = (samples.len() + width).next_power_of_two();
    let mut planner = RealFftPlanner::<f64>::new();
    let (there, back) = (planner.plan_fft_forward(size), planner.plan_fft_inverse(size));
    let spectrum = |samples: &[f64]| {
        let mut padded = samples.to_vec();
        padded.resize(size, 0.0);
        let mut spectrum = there.make_output_vec();
        there.process(&mut padded, &mut spectrum).expect("both are the size it was made for");
        spectrum
    };
    let mut both: Vec<Complex<f64>> = spectrum(samples).iter().zip(spectrum(&samples[..width])).map(|(a, b)| a * b.conj() / size as f64).collect();
    settle(&mut both, size);
    let mut out = back.make_output_vec();
    back.process(&mut both, &mut out).expect("both are the size it was made for");
    out.truncate(longest + 1);
    out
}

/// The ends of a real sound's spectrum are real: rounding may have left something else, which the way back refuses.
fn settle(spectrum: &mut [Complex<f64>], count: usize) {
    spectrum[0].im = 0.0;
    if count.is_multiple_of(2) {
        spectrum[count / 2].im = 0.0;
    }
}

/// How far from `lag` the bottom of the dip there is: that of the curve (a parabola) that fits what's around it best.
fn bottom(even: &[f64], lag: usize, longest: usize) -> f64 {
    let reach = (lag / 16).max(1);
    let around: Vec<(f64, f64)> = (lag.saturating_sub(reach).max(1)..=(lag + reach).min(longest)).map(|i| (i as f64 - lag as f64, even[i])).collect();
    let power = |n: i32| around.iter().map(|(x, _)| x.powi(n)).sum::<f64>();
    let with = |n: i32| around.iter().map(|(x, y)| x.powi(n) * y).sum::<f64>();
    let (s0, s1, s2, s3, s4) = (power(0), power(1), power(2), power(3), power(4));
    let (t0, t1, t2) = (with(0), with(1), with(2));
    let whole = s4 * (s2 * s0 - s1 * s1) - s3 * (s3 * s0 - s1 * s2) + s2 * (s3 * s1 - s2 * s2);
    let bend = (t2 * (s2 * s0 - s1 * s1) - s3 * (t1 * s0 - s1 * t0) + s2 * (t1 * s1 - s2 * t0)) / whole;
    let slope = (s4 * (t1 * s0 - t0 * s1) - t2 * (s3 * s0 - s1 * s2) + s2 * (s3 * t0 - t1 * s2)) / whole;
    if bend > 0.0 { (-slope / (2.0 * bend)).clamp(-(reach as f64), reach as f64) } else { 0.0 }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn notes_are_counted_from_a440() {
        assert_eq!(["A4", "E2", "C4", "F♯3", "B♭3", "E♭2"].map(semitones), [0, -29, -9, -15, -11, -30]);
        assert_eq!([0.2, -29.4, -9.0, -30.0].map(name), ["A4", "E2", "C4", "D♯2"]);
    }

    #[test]
    fn one_misreading_doesnt_move_the_needle() {
        assert_eq!(middle(&[110.0, 110.0, 220.0]), Some(110.0));
        assert_eq!(middle(&[110.0]), None, "read once in three: not enough");
    }
}
