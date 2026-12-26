//! The instrument's tuning and tempo, as on the Mac: on strums made here, and on the sounds ZONG_SOUNDS has (instrument.py).

use zong_core::{
    HeardWord,
    chords::chords,
    instrument::{RATE, halved, tempo_spread, tuning},
};

/// Chords strummed `seconds` apart, wandering by `wander` over 20 s, `cents` over A440.
fn strums(cents: f64, seconds: f64, wander: f64) -> Vec<f32> {
    let mut sound = vec![0.0f32; 40 * RATE as usize];
    let (mut at, mut n) = (0.0, 0);
    while at < 39.0 {
        let root = [-24, -19, -17, -22][n / 4 % 4];
        for (i, step) in [0, 7, 12, 16, 19].into_iter().enumerate() {
            let hz = 440.0 * 2f64.powf(f64::from(root + step) / 12.0 + cents / 1200.0);
            let from = ((at + 0.004 * i as f64) * RATE) as usize;
            for (k, sample) in sound[from..].iter_mut().take(RATE as usize).enumerate() {
                let t = k as f64 / RATE;
                *sample += (0.05 * (-4.0 * t).exp() * (1..5).map(|h| (std::f64::consts::TAU * hz * f64::from(h) * t).sin() / f64::from(h)).sum::<f64>()) as f32;
            }
        }
        at += seconds * (1.0 + wander * (at * std::f64::consts::TAU / 20.0).sin());
        n += 1;
    }
    sound
}

/// An organ changing chords every 2 s, wandering by `wander` over 40 s.
fn organ(wander: f64) -> Vec<f32> {
    use std::f64::consts::TAU;
    let long = 100 * RATE as usize;
    let mut starts = vec![0.0];
    while starts[starts.len() - 1] < 100.0 {
        let at = starts[starts.len() - 1];
        starts.push(at + 2.0 * (1.0 + wander * (at * TAU / 40.0).sin()));
    }
    let mut sound = vec![0.0f32; long];
    for (n, two) in starts.windows(2).enumerate() {
        let chord = [[-9, -5, -2], [-7, -4, 0], [-4, 0, 3], [-2, 2, 5]][n % 4];
        for (i, sample) in sound.iter_mut().enumerate().skip(((two[0] - 0.15) * RATE).max(0.0) as usize) {
            let t = i as f64 / RATE;
            if t > two[1] + 0.15 {
                break;
            }
            let level = ((t - two[0] + 0.15) / 0.3).min((two[1] + 0.15 - t) / 0.3).clamp(0.0, 1.0);
            let wave = |hz: f64| (TAU * hz * t).sin() + 0.4 * (2.0 * TAU * hz * t).sin() + 0.2 * (3.0 * TAU * hz * t).sin();
            *sample += (0.08 * level * chord.iter().map(|step| wave(440.0 * 2f64.powf(f64::from(*step) / 12.0))).sum::<f64>()) as f32;
        }
    }
    sound
}

#[test]
fn an_organ_is_followed_by_its_chords() {
    let read = [0.0, 0.05, 0.1].map(|wander| {
        let sound = organ(wander);
        if let Ok(folder) = std::env::var("ZONG_SOUNDS") {
            std::fs::write(format!("{folder}/organ{wander}.f32"), sound.iter().flat_map(|x| x.to_le_bytes()).collect::<Vec<u8>>()).unwrap();
        }
        tempo_spread(&sound).unwrap()
    });
    println!("organ {read:?}");
    assert!(read[0] < 0.01 && read[1] > 0.02 && read[2] > read[1], "{read:?}");
}

#[test]
fn a_guitar_is_read_right() {
    for cents in [-30.0, 0.0, 17.0] {
        assert!((tuning(&strums(cents, 0.5, 0.0)).unwrap() - cents).abs() <= 2.0);
    }
    assert!(tempo_spread(&strums(0.0, 0.5, 0.0)).unwrap() < 0.004);
    assert!(tempo_spread(&strums(0.0, 0.5, 0.05)).unwrap() > 0.02);
    let words = [0.5, 2.5, 4.5, 6.5].map(|start| HeardWord { text: String::new(), start, end: start + 1.0, line: 0 });
    for (chord, root) in chords(&strums(20.0, 0.5, 0.0), 20.0, &words).iter().zip([9, 2, 4, 11]) {
        let least = [0, 4, 7].map(|step| chord[(root + step) % 12]).into_iter().fold(1.0, f32::min);
        let others = [1, 3, 6, 8, 10].map(|step| chord[(root + step) % 12]).into_iter().fold(0.0, f32::max);
        assert!(least > others, "{root} {chord:?}");
    }
    assert_eq!((tuning(&[0.0; 44_100]), tempo_spread(&[0.0; 44_100])), (None, None));
}

#[test]
fn takes_are_read_as_on_the_mac() {
    let Ok(folder) = std::env::var("ZONG_SOUNDS") else { return };
    let expected: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(format!("{folder}/expected.json")).unwrap()).unwrap();
    std::thread::scope(|scope| {
        for (name, theirs) in expected.as_object().unwrap() {
            let folder = &folder;
            scope.spawn(move || {
                let bytes = std::fs::read(format!("{folder}/{name}.f32")).unwrap();
                let sound: Vec<f32> = bytes.chunks_exact(4).map(|x| f32::from_le_bytes(x.try_into().unwrap())).collect();
                let started = std::time::Instant::now();
                let half = halved(&sound);
                let (tuned, spread) = (tuning(&half), tempo_spread(&half));
                let at = |i: usize| HeardWord { text: String::new(), start: 5.0 + 1.5 * i as f64, end: 5.4 + 1.5 * i as f64, line: 0 };
                let chords = chords(&half, theirs["tuning"].as_f64().unwrap_or(0.0), &(0..60).map(at).collect::<Vec<_>>());
                let alike = chords
                    .iter()
                    .zip(theirs["chords"].as_array().unwrap())
                    .map(|(ours, theirs)| ours.iter().zip(theirs.as_array().unwrap()).map(|(a, b)| f64::from(*a) * b.as_f64().unwrap()).sum::<f64>());
                let mut alike: Vec<f64> = alike.collect();
                alike.sort_by(f64::total_cmp);
                println!("{name}: chords alike, the 4 least {:.4?}, typically {:.5}", &alike[..4], alike[alike.len() / 2]);
                println!("{name}: tuning {tuned:?} {}  tempo {spread:?} {}  {:.1}s", theirs["tuning"], theirs["tempo"], started.elapsed().as_secs_f32());
            });
        }
    });
}
