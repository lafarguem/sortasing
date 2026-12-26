//! Sound, brought to what the pitch tracker takes.

use std::f64::consts::PI;

const LOUDNESS: f32 = 0.1; // what's heard is brought to this RMS level (-20 dBFS)…
const MAX_GAIN: f32 = 100.0; // …by at most 40 dB

/// The samples brought to the same loudness, however far you are from the microphone.
pub fn level(samples: &mut [f32]) {
    let gain = (LOUDNESS / rms(samples).max(1e-9)).min(MAX_GAIN);
    samples.iter_mut().for_each(|x| *x *= gain);
}

/// Samples as the apps give them: 32-bit floats, as bytes.
pub fn floats(bytes: &[u8]) -> Vec<f32> {
    bytes.chunks_exact(4).map(|x| f32::from_le_bytes([x[0], x[1], x[2], x[3]])).collect()
}

pub fn bytes(floats: &[f32]) -> Vec<u8> {
    floats.iter().flat_map(|x| x.to_le_bytes()).collect()
}

pub fn rms(samples: &[f32]) -> f32 {
    let energy: f64 = samples.iter().map(|&x| f64::from(x).powi(2)).sum();
    (energy / samples.len().max(1) as f64).sqrt() as f32
}

/// From one rate to another, as scipy's resample_poly() does it: through a low-pass filter shaped by a Kaiser window.
pub struct Resampler {
    up: usize,
    down: usize,
    half: usize,
    filter: Vec<f64>,
}

impl Resampler {
    pub fn new(from: usize, to: usize) -> Self {
        let shared = gcd(from, to);
        let (up, down) = (to / shared, from / shared);
        let most = up.max(down);
        let half = 10 * most;
        let cutoff = 1.0 / most as f64;
        let mut filter: Vec<f64> = (0..=2 * half)
            .map(|i| {
                let x = i as f64 - half as f64;
                let sinc = if x == 0.0 { cutoff } else { (PI * cutoff * x).sin() / (PI * x) };
                sinc * bessel(5.0 * (1.0 - (x / half as f64).powi(2)).max(0.0).sqrt()) / bessel(5.0)
            })
            .collect();
        let total: f64 = filter.iter().sum();
        filter.iter_mut().for_each(|x| *x *= up as f64 / total);
        Self { up, down, half, filter }
    }

    /// To one sample out of `down`, keeping all but the last 9% of what that can hold.
    pub fn sharp(down: usize) -> Self {
        let half = 100 * down;
        let cutoff = 0.956 / down as f64;
        let shape = |x: f64| bessel(11.0 * (1.0 - x * x).max(0.0).sqrt()) / bessel(11.0);
        let sinc = |x: f64| if x == 0.0 { cutoff } else { (PI * cutoff * x).sin() / (PI * x) };
        let filter = (0..=2 * half).map(|i| i as f64 - half as f64).map(|x| sinc(x) * shape(x / half as f64)).collect();
        Self { up: 1, down, half, filter }
    }

    pub fn apply(&self, samples: &[f32]) -> Vec<f32> {
        if self.up == self.down {
            return samples.to_vec();
        }
        if self.up == 1 {
            let filter: Vec<f64> = self.filter.iter().rev().copied().collect();
            let last = samples.len() + self.half;
            return (self.half..last)
                .step_by(self.down)
                .map(|middle| {
                    let skipped = (self.filter.len() - 1).saturating_sub(middle);
                    let first = (middle + 1).saturating_sub(self.filter.len());
                    dot(&filter[skipped..], &samples[first..]) as f32
                })
                .collect();
        }
        (0..(samples.len() * self.up).div_ceil(self.down))
            .map(|i| {
                let middle = i * self.down + self.half; // of the filter, over the samples spread `up` apart
                let first = (middle + 1).saturating_sub(self.filter.len()).div_ceil(self.up);
                let last = (middle / self.up).min(samples.len() - 1);
                (first..=last).map(|n| self.filter[middle - n * self.up] * f64::from(samples[n])).sum::<f64>() as f32
            })
            .collect()
    }
}

/// The sum of their products, as far as both go: four at a time, which processors do at once.
fn dot(a: &[f64], b: &[f32]) -> f64 {
    let long = a.len().min(b.len());
    let ((a, a_rest), (b, b_rest)) = (a[..long].as_chunks::<4>(), b[..long].as_chunks::<4>());
    let mut sums = [0.0; 4];
    for (a, b) in a.iter().zip(b) {
        for i in 0..4 {
            sums[i] += a[i] * f64::from(b[i]);
        }
    }
    sums.iter().sum::<f64>() + a_rest.iter().zip(b_rest).map(|(a, b)| a * f64::from(*b)).sum::<f64>()
}

fn gcd(a: usize, b: usize) -> usize {
    if b == 0 { a } else { gcd(b, a % b) }
}

/// The modified Bessel function of the first kind, of order 0.
fn bessel(x: f64) -> f64 {
    let (mut term, mut sum, mut n) = (1.0, 1.0, 1.0);
    while term > 1e-12 * sum {
        term *= (x / (2.0 * n)).powi(2);
        sum += term;
        n += 1.0;
    }
    sum
}
