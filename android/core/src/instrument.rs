//! What the instrument tells: how it's tuned, and how steady it plays (zong's rating.py, with what librosa does for it).

use crate::{rating::median, sound::{Resampler, rms}, spectrum::{BINS, SIZE, Spectrum, mel_bands}};
use realfft::{RealFftPlanner, num_complex::Complex};
use std::f64::consts::PI;

pub const RATE: f64 = 22_050.0;
const SILENCE: f32 = 1e-3; // quieter than that, there's no instrument
const EDGE: f64 = 5.0; // seconds at either end that aren't judged for timing
const TEMPO_RANGE: f64 = 1.13; // the tempo is looked for this close to the song's
const SUSTAINED: f64 = 0.01; // with less of its energy in attacks, it has none to follow
const FEWEST_ATTACKS: usize = 16;
const FEWEST_WINDOWS: usize = 10;
const WINDOW: f64 = 8.0; // seconds each tempo is read over
const HOP: usize = 256;

/// At half the rate, without what that can't hold.
pub fn halved(samples: &[f32]) -> Vec<f32> {
    Resampler::sharp(2).apply(samples)
}

/// In cents from A440. None if there's no instrument.
pub fn tuning(sound: &[f32]) -> Option<f64> {
    if rms(sound) < SILENCE {
        return None;
    }
    let mut peaks = Vec::new(); // the pitch of each, and how loud it is
    for loud in Spectrum::of(sound, SIZE / 4).loudness() {
        let least = 0.1 * loud.iter().copied().fold(0.0, f32::max);
        let over = |bin: usize| if loud[bin] > least { loud[bin] } else { 0.0 };
        for bin in 1..BINS - 1 {
            let hz = bin as f64 * RATE / SIZE as f64;
            if (150.0..4000.0).contains(&hz) && over(bin) > over(bin - 1) && over(bin) >= over(bin + 1) {
                let bend = loud[bin + 1] + loud[bin - 1] - 2.0 * loud[bin];
                let lean = (loud[bin + 1] - loud[bin - 1]) / 2.0;
                let shift = if lean.abs() >= bend.abs() { 0.0 } else { -lean / bend };
                peaks.push(((bin as f64 + f64::from(shift)) * RATE / SIZE as f64, f64::from(loud[bin] + 0.5 * lean * shift)));
            }
        }
    }
    if peaks.is_empty() {
        return Some(0.0);
    }
    let typical = median(&peaks.iter().map(|peak| peak.1).collect::<Vec<_>>());
    let mut counts = [0; 100]; // by how many cents they're off
    for (hz, _) in peaks.iter().filter(|peak| peak.1 >= typical) {
        let off = (12.0 * (hz / 440.0).log2() + 0.5).rem_euclid(1.0);
        counts[((off * 100.0) as usize).min(99)] += 1;
    }
    let most = counts.iter().max().and_then(|most| counts.iter().position(|count| count == most)).unwrap_or(50);
    Some(most as f64 - 50.0)
}

/// How much the tempo wanders, relative to its average. None if there's too little to tell.
pub fn tempo_spread(sound: &[f32]) -> Option<f64> {
    if (sound.len() as f64) < RATE * (2.0 * EDGE + 20.0) || rms(sound) < SILENCE {
        return None;
    }
    let (half, middle) = (30 * RATE as usize, sound.len() / 2);
    if attacks_share(&sound[middle.saturating_sub(half)..(middle + half).min(sound.len())]) < SUSTAINED {
        return None;
    }
    let (rises, duration) = (rises(sound), sound.len() as f64 / RATE);
    let judged = attacks(&rises).into_iter().map(|at| (at * HOP) as f64 / RATE).filter(|at| *at > EDGE && *at < duration - EDGE).count();
    if judged < FEWEST_ATTACKS {
        return None;
    }
    let fps = RATE / HOP as f64;
    let repeats = repeats(&rises, (WINDOW * fps) as usize);
    let bpm = tempo(&repeats, fps);
    let shortest = (fps * 60.0 / (bpm * TEMPO_RANGE)) as usize;
    let longest = (fps * 60.0 * TEMPO_RANGE / bpm).ceil() as usize;
    let mut local = Vec::new();
    for (i, column) in repeats.iter().enumerate() {
        let at = i as f64 / fps;
        if at < EDGE + WINDOW / 2.0 || at > duration - EDGE - WINDOW / 2.0 {
            continue;
        }
        let near = &column[shortest..=longest.min(column.len() - 1)];
        let k = first_most(near.iter().copied());
        if k == 0 || k == near.len() - 1 {
            continue; // no beat within the range
        }
        let (a, b, c) = (f64::from(near[k - 1]), f64::from(near[k]), f64::from(near[k + 1]));
        let bend = a - 2.0 * b + c;
        let shift = if bend == 0.0 { 0.0 } else { 0.5 * (a - c) / bend };
        local.push(60.0 * fps / ((shortest + k) as f64 + shift));
    }
    if local.len() < FEWEST_WINDOWS {
        return None;
    }
    let typical = median(&local);
    Some(1.4826 * median(&local.iter().map(|tempo| (tempo / typical - 1.0).abs()).collect::<Vec<_>>()))
}

fn first_most(values: impl Iterator<Item = f32>) -> usize {
    values.enumerate().fold((0, f32::NEG_INFINITY), |best, (i, value)| if value > best.1 { (i, value) } else { best }).0
}

/// How much of its energy is in attacks, rather than in what's sustained.
fn attacks_share(sound: &[f32]) -> f64 {
    const AROUND: usize = 31;
    let spectrum = Spectrum::of(sound, SIZE / 4);
    let loud = spectrum.loudness();
    let bins: Vec<Vec<f32>> = (0..BINS).map(|bin| medians(&loud.iter().map(|moment| moment[bin]).collect::<Vec<_>>(), AROUND)).collect();
    let moments: Vec<Vec<f32>> = loud.iter().map(|moment| medians(moment, AROUND)).collect();
    let attack = |t: usize, bin: usize| {
        let (held, struck) = (bins[bin][t], moments[t][bin]);
        let most = held.max(struck);
        if most < f32::MIN_POSITIVE { 0.5 } else { (struck / most).powi(2) / ((struck / most).powi(2) + (held / most).powi(2)) }
    };
    let struck = spectrum.energy(attack, sound.len());
    let held = spectrum.energy(|t, bin| 1.0 - attack(t, bin), sound.len());
    struck / (struck + held).max(f64::MIN_POSITIVE)
}

/// Each value as the median of those `around` it: past either end, they go back the way they came.
fn medians(values: &[f32], around: usize) -> Vec<f32> {
    let (half, long) = ((around / 2) as isize, values.len() as isize);
    let value = |i: isize| {
        let at = i.rem_euclid(2 * long);
        values[(if at < long { at } else { 2 * long - 1 - at }) as usize]
    };
    let mut sorted: Vec<f32> = (-half..=half).map(value).collect();
    sorted.sort_by(f32::total_cmp);
    let mut found = Vec::with_capacity(values.len());
    for i in 0..long {
        found.push(sorted[around / 2]);
        let (old, new) = (value(i - half), value(i + half + 1));
        sorted.remove(sorted.partition_point(|x| *x < old));
        sorted.insert(sorted.partition_point(|x| *x < new), new);
    }
    found
}

/// How much louder it gets, moment by moment, over all bands.
fn rises(sound: &[f32]) -> Vec<f32> {
    const LATE: usize = 1 + SIZE / (2 * HOP); // each moment's sound starts before it
    let bands = mel_bands(128, RATE);
    let mut loud: Vec<Vec<f32>> = Spectrum::of(sound, HOP)
        .loudness()
        .iter()
        .map(|moment| bands.iter().map(|(first, weights)| {
            let power: f32 = weights.iter().zip(&moment[*first..]).map(|(weight, loud)| weight * loud * loud).sum();
            10.0 * power.max(1e-10).log10()
        }).collect())
        .collect();
    let least = loud.iter().flatten().copied().fold(f32::NEG_INFINITY, f32::max) - 80.0;
    loud.iter_mut().flatten().for_each(|x| *x = x.max(least));
    let grown = loud.windows(2).map(|two| two[1].iter().zip(&two[0]).map(|(now, before)| (now - before).max(0.0)).sum::<f32>() / 128.0);
    std::iter::repeat_n(0.0, LATE).chain(grown).take(loud.len()).collect()
}

/// When something's struck.
fn attacks(rises: &[f32]) -> Vec<usize> {
    let (before, around, wait) = (2, 8, 2); // moments
    let least = rises.iter().copied().fold(f32::INFINITY, f32::min);
    let most = rises.iter().copied().fold(f32::NEG_INFINITY, f32::max) - least;
    if most <= 0.0 {
        return Vec::new();
    }
    let rises: Vec<f32> = rises.iter().map(|x| (x - least) / most).collect();
    let mut found: Vec<usize> = Vec::new();
    for i in 0..rises.len() {
        let near = &rises[i.saturating_sub(around)..(i + around + 1).min(rises.len())];
        let peak = rises[i.saturating_sub(before)..=i].iter().all(|x| *x <= rises[i]);
        if peak && rises[i] >= near.iter().sum::<f32>() / near.len() as f32 + 0.07 && found.last().is_none_or(|last| i > last + wait) {
            found.push(i);
        }
    }
    found
}

/// Around each moment, how much it repeats itself after so many moments.
fn repeats(rises: &[f32], long: usize) -> Vec<Vec<f32>> {
    let half = long / 2;
    let (first, last) = (rises[0], rises[rises.len() - 1]);
    let ramp = |i: usize| i as f32 / half as f32;
    let padded: Vec<f32> = (0..half).map(|i| first * ramp(i)).chain(rises.iter().copied()).chain((0..half).rev().map(|i| last * ramp(i))).collect();
    let window: Vec<f32> = (0..long).map(|i| (0.5 - 0.5 * (2.0 * PI * i as f64 / long as f64).cos()) as f32).collect();
    let size = (2 * long).next_power_of_two();
    let mut planner = RealFftPlanner::<f32>::new();
    let (there, back) = (planner.plan_fft_forward(size), planner.plan_fft_inverse(size));
    let (mut buffer, mut spectrum) = (there.make_input_vec(), there.make_output_vec());
    (0..rises.len())
        .map(|at| {
            buffer.fill(0.0);
            for i in 0..long {
                buffer[i] = padded.get(at + i).copied().unwrap_or(0.0) * window[i];
            }
            there.process(&mut buffer, &mut spectrum).expect("both are the size it was made for");
            spectrum.iter_mut().for_each(|z| *z = Complex::new(z.norm_sqr(), 0.0));
            back.process(&mut spectrum, &mut buffer).expect("both are the size it was made for");
            let most = buffer[..long].iter().fold(0.0f32, |most, x| most.max(x.abs()));
            let scale = if most / (size as f32) < f32::MIN_POSITIVE { size as f32 } else { most };
            buffer[..long].iter().map(|x| x / scale).collect()
        })
        .collect()
}

/// The song's, in beats a minute: the likeliest is around 120.
fn tempo(repeats: &[Vec<f32>], fps: f64) -> f64 {
    let bpm = |lag: usize| 60.0 * fps / lag as f64;
    let (mut best, mut most) = (1, f64::NEG_INFINITY);
    for lag in 1..repeats[0].len() {
        if bpm(lag) >= 320.0 {
            continue;
        }
        let typical = repeats.iter().map(|column| f64::from(column[lag])).sum::<f64>() / repeats.len() as f64;
        let score = (1e6 * typical).ln_1p() - 0.5 * (bpm(lag) / 120.0).log2().powi(2);
        if score > most {
            (best, most) = (lag, score);
        }
    }
    bpm(best)
}
