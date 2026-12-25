//! The picture of a sound the pitch tracker (RMVPE) reads: how loud each of 128 bands is, every 10 ms.

use realfft::{RealFftPlanner, RealToComplex, num_complex::Complex};
use std::{f32::consts::PI, sync::Arc};

pub const RATE: usize = 16_000;
pub const HOP: usize = 160;
pub const BANDS: usize = 128;
const SIZE: usize = 1024;
const LOWEST: f64 = 30.0;
const HIGHEST: f64 = 8000.0;
const FLOOR: f32 = 1e-5;
const MULTIPLE: usize = 32; // the tracker halves the picture's length 5 times

pub struct Mel {
    fft: Arc<dyn RealToComplex<f32>>,
    window: Vec<f32>,
    bands: Vec<(usize, Vec<f32>)>, // for each band, the first frequency it takes in, and how much of each from there
}

impl Mel {
    pub fn new() -> Self {
        let window = (0..SIZE).map(|i| 0.5 - 0.5 * (2.0 * PI * i as f32 / SIZE as f32).cos()).collect();
        Self { fft: RealFftPlanner::new().plan_fft_forward(SIZE), window, bands: bands() }
    }

    /// The picture, band by band, and how many moments long it is, once lengthened to what the tracker takes.
    pub fn of(&self, samples: &[f32]) -> (Vec<f32>, usize) {
        let frames = samples.len() / HOP + 1;
        let long = frames.div_ceil(MULTIPLE) * MULTIPLE;
        let mut picture = vec![0.0; BANDS * long];
        let mut buffer = vec![0.0; SIZE];
        let mut spectrum = self.fft.make_output_vec();
        for frame in 0..frames {
            let start = (frame * HOP) as isize - (SIZE / 2) as isize;
            for (i, value) in buffer.iter_mut().enumerate() {
                *value = samples[mirrored(start + i as isize, samples.len())] * self.window[i];
            }
            self.fft.process(&mut buffer, &mut spectrum).expect("both are the size it was made for");
            for (band, (first, weights)) in self.bands.iter().enumerate() {
                let loud: f32 = weights.iter().zip(&spectrum[*first..]).map(|(w, z): (_, &Complex<f32>)| w * z.norm()).sum();
                picture[band * long + frame] = loud.max(FLOOR).ln();
            }
        }
        (picture, long)
    }
}

/// Past either end, the sound is taken to go back the way it came.
fn mirrored(at: isize, length: usize) -> usize {
    let last = length as isize - 1;
    let at = if at < 0 { -at } else { at };
    (if at > last { 2 * last - at } else { at }).clamp(0, last) as usize
}

/// Triangles, evenly spaced on the mel scale, each as large as it's wide.
fn bands() -> Vec<(usize, Vec<f32>)> {
    let mel = |hz: f64| 2595.0 * (1.0 + hz / 700.0).log10();
    let hz = |mel: f64| 700.0 * (10f64.powf(mel / 2595.0) - 1.0);
    let edges: Vec<f64> = (0..BANDS + 2)
        .map(|i| hz(mel(LOWEST) + (mel(HIGHEST) - mel(LOWEST)) * i as f64 / (BANDS + 1) as f64))
        .collect();
    edges
        .windows(3)
        .map(|edge| {
            let weight = |bin: usize| {
                let f = (bin * RATE) as f64 / SIZE as f64;
                let rise = (f - edge[0]) / (edge[1] - edge[0]);
                let fall = (edge[2] - f) / (edge[2] - edge[1]);
                (rise.min(fall).max(0.0) * 2.0 / (edge[2] - edge[0])) as f32
            };
            let within: Vec<usize> = (0..=SIZE / 2).filter(|&bin| weight(bin) > 0.0).collect();
            (within.first().copied().unwrap_or(0), within.iter().map(|&bin| weight(bin)).collect())
        })
        .collect()
}
