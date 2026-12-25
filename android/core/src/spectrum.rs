//! Pictures of a sound: how loud each frequency is, moment by moment, as librosa draws them.

use realfft::{RealFftPlanner, num_complex::Complex};
use std::f64::consts::PI;

pub const SIZE: usize = 2048;
pub const BINS: usize = SIZE / 2 + 1;

/// One moment after the other, `hop` samples apart, each centered on its own: past either end is silence.
pub struct Spectrum {
    pub hop: usize,
    pub moments: Vec<Vec<Complex<f32>>>,
}

fn window() -> Vec<f32> {
    (0..SIZE).map(|i| (0.5 - 0.5 * (2.0 * PI * i as f64 / SIZE as f64).cos()) as f32).collect()
}

impl Spectrum {
    pub fn of(samples: &[f32], hop: usize) -> Self {
        let (fft, window) = (RealFftPlanner::new().plan_fft_forward(SIZE), window());
        let mut buffer = vec![0.0; SIZE];
        let moments = (0..=samples.len() / hop)
            .map(|moment| {
                for (i, value) in buffer.iter_mut().enumerate() {
                    let at = (moment * hop + i).checked_sub(SIZE / 2);
                    *value = at.and_then(|at| samples.get(at)).copied().unwrap_or(0.0) * window[i];
                }
                let mut spectrum = fft.make_output_vec();
                fft.process(&mut buffer, &mut spectrum).expect("both are the size it was made for");
                spectrum
            })
            .collect();
        Self { hop, moments }
    }

    pub fn loudness(&self) -> Vec<Vec<f32>> {
        self.moments.iter().map(|moment| moment.iter().map(|z| z.norm()).collect()).collect()
    }

    /// The energy of the sound this is the picture of, once each of its frequencies is multiplied by `share`.
    pub fn energy(&self, share: impl Fn(usize, usize) -> f32, long: usize) -> f64 {
        let (fft, window) = (RealFftPlanner::new().plan_fft_inverse(SIZE), window());
        let mut sound = vec![0.0f32; long + 2 * SIZE];
        let mut overlap = vec![0.0f32; long + 2 * SIZE];
        let mut buffer = fft.make_output_vec();
        for (t, moment) in self.moments.iter().enumerate() {
            let mut shared: Vec<_> = moment.iter().enumerate().map(|(bin, z)| z * share(t, bin)).collect();
            shared[0].im = 0.0;
            shared[BINS - 1].im = 0.0;
            fft.process(&mut shared, &mut buffer).expect("both are the size it was made for");
            for (i, value) in buffer.iter().enumerate() {
                let at = t * self.hop + i; // half a window later than in the sound
                if at < sound.len() {
                    sound[at] += value * window[i] / SIZE as f32;
                    overlap[at] += window[i] * window[i];
                }
            }
        }
        (SIZE / 2..SIZE / 2 + long).map(|i| f64::from(if overlap[i] > f32::MIN_POSITIVE { sound[i] / overlap[i] } else { sound[i] }).powi(2)).sum()
    }
}

/// For each of `count` bands evenly spaced on the mel scale (Slaney's) up to half the rate: the first bin it takes in, and how
/// much of each from there.
pub fn mel_bands(count: usize, rate: f64) -> Vec<(usize, Vec<f32>)> {
    let (step, knee) = (200.0 / 3.0, 1000.0); // evenly spaced up to there, then by ratios
    let ratio = 6.4f64.ln() / 27.0;
    let hz = |mel: f64| if mel < knee / step { mel * step } else { knee * (ratio * (mel - knee / step)).exp() };
    let most = knee / step + (rate / 2.0 / knee).ln() / ratio;
    let edges: Vec<f64> = (0..count + 2).map(|i| hz(most * i as f64 / (count + 1) as f64)).collect();
    edges
        .windows(3)
        .map(|edge| {
            let weight = |bin: usize| {
                let f = bin as f64 * rate / SIZE as f64;
                let (rise, fall) = ((f - edge[0]) / (edge[1] - edge[0]), (edge[2] - f) / (edge[2] - edge[1]));
                (rise.min(fall).max(0.0) * 2.0 / (edge[2] - edge[0])) as f32
            };
            let within: Vec<usize> = (0..BINS).filter(|&bin| weight(bin) > 0.0).collect();
            (within.first().copied().unwrap_or(0), within.iter().map(|&bin| weight(bin)).collect())
        })
        .collect()
}
