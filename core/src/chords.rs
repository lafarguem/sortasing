//! The chords an instrument plays, as librosa's chroma_cqt() has them for zong's melody.py and rating.py.

use crate::{
    compare::HeardWord,
    instrument::{RATE, halved},
    rating::median,
};
use std::f64::consts::{PI, TAU};

const HOP: usize = 2048; // a reading about every 0.1 s
const OCTAVES: usize = 7;
const PER_OCTAVE: usize = 36;
const LOWEST: f64 = 32.703_195_662_574_83; // C1

/// What's looked for of one frequency: a few of its waves, rising and fading.
struct Wave {
    note: usize, // from C
    scale: f64,
    waves: Vec<(f32, f32)>,
}

/// How strong each of the 12 notes is under each word, from C. `tuning` is the instrument's, in cents: a third of it is made up
/// for, as on the Mac (librosa counts it in the steps it reads, 3 to a semitone), whose takes these are compared with.
pub fn chords(sound: &[f32], tuning: f64, words: &[HeardWord]) -> Vec<Vec<f32>> {
    let readings = readings(sound, tuning, HOP);
    let at = |seconds: f64| (seconds * RATE / HOP as f64) as usize;
    words
        .iter()
        .map(|word| {
            let from = at(word.start).min(readings.len() - 1);
            let under = &readings[from..(at(word.end) + 1).max(from + 1).min(readings.len())];
            let mean: Vec<f64> = (0..12).map(|note| under.iter().map(|reading| reading[note]).sum::<f64>() / under.len() as f64).collect();
            let long = mean.iter().map(|x| x * x).sum::<f64>().sqrt().max(1e-9);
            mean.iter().map(|x| ((x / long * 1000.0).round() / 1000.0) as f32).collect()
        })
        .collect()
}

/// How far the harmony moves from each moment to the next, `hop` samples later. Each is first heard as the median of those most
/// like it through the song, which leaves nothing but the chords. `tuning` is in hundredths of the steps read.
pub fn changes(sound: &[f32], tuning: f64, hop: usize) -> Vec<f32> {
    const APART: usize = 5; // moments: closer ones are alike anyway
    let harmony: Vec<[f32; 6]> = readings(sound, tuning, hop).iter().map(placed).collect();
    let alike = 2 * ((harmony.len() - 2 * APART + 1) as f64).sqrt().ceil() as usize;
    let away = |a: &[f32; 6], b: &[f32; 6]| a.iter().zip(b).map(|(x, y)| (x - y) * (x - y)).sum::<f32>();
    let mut others = Vec::with_capacity(harmony.len());
    let chords: Vec<[f64; 6]> = harmony
        .iter()
        .enumerate()
        .map(|(i, here)| {
            others.clear();
            others.extend(harmony.iter().enumerate().filter(|(j, _)| i.abs_diff(*j) >= APART).map(|(j, there)| (away(here, there), j)));
            let count = alike.min(others.len());
            others.select_nth_unstable_by(count - 1, |a, b| a.0.total_cmp(&b.0));
            std::array::from_fn(|k| median(&others[..count].iter().map(|(_, j)| f64::from(harmony[*j][k])).collect::<Vec<_>>()))
        })
        .collect();
    let moved = chords.windows(2).map(|two| two[0].iter().zip(&two[1]).map(|(a, b)| (a - b).powi(2)).sum::<f64>().sqrt() as f32);
    std::iter::once(0.0).chain(moved).collect()
}

/// Where a chord is on the circles of fifths, minor thirds and major thirds: those that sound close are close.
fn placed(reading: &[f64; 12]) -> [f32; 6] {
    let total = reading.iter().sum::<f64>().max(f64::from(f32::MIN_POSITIVE));
    let circles = [(7.0 / 6.0, 1.0), (1.5, 1.0), (2.0 / 3.0, 0.5)];
    std::array::from_fn(|k| {
        let (turn, wide) = circles[k / 2];
        let quarter = if k % 2 == 0 { 0.5 } else { 0.0 };
        reading.iter().enumerate().map(|(note, loud)| wide * (PI * (turn * note as f64 - quarter)).cos() * loud / total).sum::<f64>() as f32
    })
}

fn readings(sound: &[f32], tuning: f64, hop: usize) -> Vec<[f64; 12]> {
    let mut readings = vec![[0.0; 12]; sound.len() / hop + 1];
    let mut sound = sound.to_vec();
    for octave in 0..OCTAVES {
        // the highest first: each is read at half the rate of the one over it
        if octave > 0 {
            sound = halved(&sound);
        }
        let waves = waves(OCTAVES - 1 - octave, tuning, RATE / f64::from(1 << octave));
        for (i, reading) in readings.iter_mut().enumerate() {
            let middle = (i * hop) >> octave;
            for wave in &waves {
                let before = wave.waves.len() / 2;
                let skipped = before.saturating_sub(middle);
                let heard = sound.get((middle + skipped).saturating_sub(before)..).unwrap_or_default();
                let (mut a, mut b) = (0.0f32, 0.0f32);
                for ((cosine, sine), x) in wave.waves[skipped..].iter().zip(heard) {
                    a += cosine * x;
                    b += sine * x;
                }
                reading[wave.note] += wave.scale * f64::from(a.hypot(b));
            }
        }
    }
    for reading in &mut readings {
        let most = reading.iter().copied().fold(0.0, f64::max);
        if most > f64::from(f32::MIN_POSITIVE) {
            reading.iter_mut().for_each(|x| *x /= most);
        }
    }
    readings
}

fn waves(octave: usize, tuning: f64, rate: f64) -> Vec<Wave> {
    let ratio = 2f64.powf(2.0 / PER_OCTAVE as f64);
    let count = (ratio + 1.0) / (ratio - 1.0); // of waves in each
    (0..PER_OCTAVE)
        .map(|step| {
            let hz = LOWEST * 2f64.powf(octave as f64 + step as f64 / PER_OCTAVE as f64 + tuning / 100.0 / PER_OCTAVE as f64);
            let long = count * rate / hz;
            let half = (long / 2.0) as usize;
            let shape = |i: usize| 0.5 - 0.5 * (PI * i as f64 / half as f64).cos();
            let total: f64 = (0..2 * half).map(shape).sum();
            let waves =
                (0..2 * half).map(|i| (shape(i) / total, TAU * hz / rate * i as f64)).map(|(x, turn)| ((x * turn.cos()) as f32, (x * turn.sin()) as f32));
            Wave { note: (step + 1) / 3 % 12, scale: hz.powf(-0.5), waves: waves.collect() }
        })
        .collect()
}
