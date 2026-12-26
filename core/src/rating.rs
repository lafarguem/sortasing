//! How a take rates (src/zong/rating.py tells why each number is what it is).

pub const HOP: f64 = 0.01; // seconds from one reading of the pitch to the next
const STEADY: f64 = 1500.0; // cents a second: slides between notes are faster, vibrato isn't
const HELD: f64 = 0.2; // seconds a note is held for its pitch to be rated
const FEWEST_NOTES: usize = 10;
const MAJOR: [f64; 7] = [0.0, 2.0, 4.0, 5.0, 7.0, 9.0, 11.0];

pub fn median(values: &[f64]) -> f64 {
    let mut sorted = values.to_vec();
    sorted.sort_by(f64::total_cmp);
    let half = sorted.len() / 2;
    if sorted.len() % 2 == 1 { sorted[half] } else { (sorted[half - 1] + sorted[half]) / 2.0 }
}

/// To the hundredth, as times are kept: the nearest to what it is, not to what it is times a hundred.
pub fn hundredths(value: f64) -> f64 {
    format!("{value:.2}").parse().unwrap_or(value)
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

/// What measures score 10, and 0, and how much pitch counts for in the total, timing being the rest: as in the Mac's settings.
#[derive(Clone, Debug, uniffi::Record)]
pub struct Marks {
    pub pitch_best_cents: f64,
    pub pitch_worst_cents: f64,
    pub timing_best_percent: f64,
    pub timing_worst_percent: f64,
    pub melody_best_cents: f64,
    pub melody_worst_cents: f64,
    pub pitch_weight_percent: f64,
}

/// Unless you choose others.
#[uniffi::export]
pub fn usual_marks() -> Marks {
    Marks {
        // Four professional recordings (a studio one, three acoustic covers) measured 9-17¢, and an amateur's takes 6-40¢
        // (median 27¢). Hence 10/10 at 12¢, a little under professional level to leave room at the top, and 0/10 at 38¢,
        // where notes picked at random land, which makes 25¢ (still passable) a 5.
        pitch_best_cents: 12.0,
        pitch_worst_cents: 38.0,
        // The same professional recordings measured ±0.1-2.1% (a loose, stripped-back one ±5%); on synthetic takes, a steady
        // player measured ±0% and rushing 12% over a song ±3.5%.
        timing_best_percent: 1.0,
        timing_worst_percent: 6.0,
        // How far lines typically are from the melody: a professional cover measured 12¢ against the original, so 10/10 at
        // 15¢; 0/10 at 100¢, a whole semitone off.
        melody_best_cents: 15.0,
        melody_worst_cents: 100.0,
        pitch_weight_percent: 60.0,
    }
}

/// Whether they make sense: what scores 10 is less than what scores 0, and pitch counts for some share of the total.
#[uniffi::export]
pub fn make_sense(marks: &Marks) -> bool {
    let apart = |best: f64, worst: f64| 0.0 <= best && best < worst;
    apart(marks.pitch_best_cents, marks.pitch_worst_cents)
        && apart(marks.timing_best_percent, marks.timing_worst_percent)
        && apart(marks.melody_best_cents, marks.melody_worst_cents)
        && (0.0..=100.0).contains(&marks.pitch_weight_percent)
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
pub fn scores(pitch: Option<f64>, tempo: Option<f64>, melody: Option<f64>, marks: &Marks) -> Scores {
    let score = |value: f64, best: f64, worst: f64| (10.0 * (worst - value) / (worst - best)).clamp(0.0, 10.0);
    let pitch = match melody {
        Some(off) => Some(score(off, marks.melody_best_cents, marks.melody_worst_cents)),
        None => pitch.map(|off| score(off, marks.pitch_best_cents, marks.pitch_worst_cents)),
    };
    let timing = tempo.map(|spread| score(100.0 * spread, marks.timing_best_percent, marks.timing_worst_percent));
    let weight = marks.pitch_weight_percent / 100.0;
    let counted = [(pitch, weight), (timing, 1.0 - weight)].into_iter().filter_map(|(score, weight)| Some((score?, weight)).filter(|_| weight > 0.0));
    let (sum, total) = counted.fold((0.0, 0.0), |(sum, total), (score, weight)| (sum + score * weight, total + weight));
    Scores { overall: (total > 0.0).then(|| sum / total), pitch, timing }
}
