//! How a take rates (zong's rating.py, which tells why each number is what it is).

pub const HOP: f64 = 0.01; // seconds from one reading of the pitch to the next
const STEADY: f64 = 1500.0; // cents a second: slides between notes are faster, vibrato isn't
const HELD: f64 = 0.2; // seconds a note is held for its pitch to be rated
const FEWEST_NOTES: usize = 10;
const MAJOR: [f64; 7] = [0.0, 2.0, 4.0, 5.0, 7.0, 9.0, 11.0];
const PITCH: (f64, f64) = (12.0, 38.0); // what scores 10, and 0
const TEMPO: (f64, f64) = (0.01, 0.06);
const MELODY: (f64, f64) = (15.0, 100.0);
const PITCH_WEIGHT: f64 = 0.6;

pub fn median(values: &[f64]) -> f64 {
    let mut sorted = values.to_vec();
    sorted.sort_by(f64::total_cmp);
    let half = sorted.len() / 2;
    if sorted.len() % 2 == 1 { sorted[half] } else { (sorted[half - 1] + sorted[half]) / 2.0 }
}

/// Where notes are held for that long: the first moment, and the one after the last, of each.
#[uniffi::export]
pub fn held(cents: &[f64], voiced: &[bool], seconds: f64) -> Vec<Vec<u32>> {
    stretches(cents, voiced, seconds).into_iter().map(|(from, to)| vec![from as u32, to as u32]).collect()
}

pub fn stretches(cents: &[f64], voiced: &[bool], seconds: f64) -> Vec<(usize, usize)> {
    let least = (seconds / HOP + 1e-9) as usize;
    let mut found = Vec::new();
    let mut start = 0;
    while start < cents.len() {
        if !voiced[start] {
            start += 1;
            continue;
        }
        let end = (start..cents.len()).find(|&i| !voiced[i]).unwrap_or(cents.len());
        if end - start >= least {
            let smooth = smoothed(&cents[start..end]);
            let steady: Vec<bool> = (0..smooth.len()).map(|i| slope(&smooth, i).abs() < STEADY * HOP).collect();
            let mut i = 0;
            while i < smooth.len() {
                if !steady[i] {
                    i += 1;
                    continue;
                }
                let j = (i..smooth.len()).find(|&j| !steady[j] || (smooth[j] - smooth[i]).abs() >= 50.0).unwrap_or(smooth.len());
                if j - i >= least {
                    found.push((start + i, start + j));
                }
                i = j;
            }
        }
        start = end;
    }
    found
}

/// Each moment as the median of the 11 around it.
fn smoothed(cents: &[f64]) -> Vec<f64> {
    let last = cents.len() as isize - 1;
    (0..=last).map(|i| median(&std::array::from_fn::<f64, 11, _>(|k| cents[(i + k as isize - 5).clamp(0, last) as usize]))).collect()
}

fn slope(values: &[f64], i: usize) -> f64 {
    let (before, after) = (i.saturating_sub(1), (i + 1).min(values.len() - 1));
    if before == after { 0.0 } else { (values[after] - values[before]) / (after - before) as f64 }
}

/// How far the held notes typically are from the song's scale, and where they sit against it (under it if negative) when
/// there's an instrument to go by. In cents.
#[derive(Clone, Debug, uniffi::Record)]
pub struct Pitch {
    pub off: f64,
    pub lean: Option<f64>,
}

/// None if there's too little singing to tell. `tuning` is the instrument's, in cents from A440.
#[uniffi::export]
pub fn pitch(cents: &[f64], voiced: &[bool], tuning: Option<f64>) -> Option<Pitch> {
    let notes: Vec<f64> = stretches(cents, voiced, HELD).into_iter().map(|(from, to)| median(&cents[from..to])).collect();
    if notes.len() < FEWEST_NOTES {
        return None;
    }
    let offsets = off_scale(&notes, tuning.unwrap_or_else(|| own_tuning(&notes)));
    let off = median(&offsets.iter().map(|x| x.abs()).collect::<Vec<_>>());
    Some(Pitch { off, lean: tuning.map(|_| median(&offsets)) })
}

/// How far each note is from the nearest one of the major scale they fit best.
fn off_scale(notes: &[f64], tuning: f64) -> Vec<f64> {
    let mut best: Option<(f64, Vec<f64>)> = None;
    for root in 0..12 {
        let nearest: Vec<f64> = notes
            .iter()
            .map(|note| {
                let away = MAJOR.map(|step| ((note - tuning) / 100.0 - (f64::from(root) + step) % 12.0 + 6.0).rem_euclid(12.0) - 6.0);
                away.into_iter().min_by(|a, b| a.abs().total_cmp(&b.abs())).unwrap_or(0.0)
            })
            .collect();
        let typical = nearest.iter().map(|x| x.abs()).sum::<f64>() / notes.len() as f64;
        if best.as_ref().is_none_or(|(least, _)| typical < *least) {
            best = Some((typical, nearest));
        }
    }
    best.map(|(_, nearest)| nearest.iter().map(|x| 100.0 * x).collect()).unwrap_or_default()
}

/// What notes sung without an instrument are tuned to, in cents from A440.
pub fn own_tuning(notes: &[f64]) -> f64 {
    let turn = std::f64::consts::TAU / 100.0;
    let (sine, cosine) = notes.iter().fold((0.0, 0.0), |(s, c), note| (s + (note * turn).sin(), c + (note * turn).cos()));
    sine.atan2(cosine) / turn
}

/// Out of 10.
#[derive(Clone, Debug, uniffi::Record)]
pub struct Scores {
    pub overall: Option<f64>,
    pub pitch: Option<f64>,
    pub timing: Option<f64>,
}

/// `melody` is how far it typically is from the song's melody, when it could be compared: it's then what its pitch is rated on.
#[uniffi::export]
pub fn scores(pitch: Option<f64>, tempo: Option<f64>, melody: Option<f64>) -> Scores {
    let score = |value: f64, (best, worst): (f64, f64)| (10.0 * (worst - value) / (worst - best)).clamp(0.0, 10.0);
    let pitch = melody.map(|x| score(x, MELODY)).or(pitch.map(|x| score(x, PITCH)));
    let timing = tempo.map(|x| score(x, TEMPO));
    let overall = match (pitch, timing) {
        (Some(pitch), Some(timing)) => Some(PITCH_WEIGHT * pitch + (1.0 - PITCH_WEIGHT) * timing),
        _ => pitch.or(timing),
    };
    Scores { overall, pitch, timing }
}
