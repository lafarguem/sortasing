//! The same as zong's Python gave for all this before it was done here: your pitch as you sing and strings (expected.json), the
//! rating and the recognition (rated.json).

use serde_json::Value;
use zong_core::{
    Heard, HeardWord, Known, Listening, Live, Melody, Note, Playing, Sung, Wav, compare, head, held, matches, mend, outline, pitch, scores, sings_another,
    tuned, tunings, usual_marks,
};

fn expected() -> Value {
    serde_json::from_str(include_str!("expected.json")).unwrap()
}

fn floats(value: &Value) -> Vec<f32> {
    value.as_array().unwrap().iter().map(|x| x.as_f64().unwrap() as f32).collect()
}

fn bytes(value: &Value) -> Vec<u8> {
    floats(value).iter().flat_map(|x| x.to_le_bytes()).collect()
}

fn furthest(a: &[f32], b: &[f32]) -> f32 {
    assert_eq!(a.len(), b.len());
    a.iter().zip(b).map(|(a, b)| (a - b).abs()).fold(0.0, f32::max)
}

#[test]
fn a_voice_is_read_the_same() {
    let expected = expected();
    let live = Live::new(48_000);
    assert!(live.look().is_none());
    live.hear(&bytes(&expected["voice"]));
    let window = live.look().unwrap();
    assert!(furthest(&window.picture.chunks_exact(4).map(|x| f32::from_le_bytes(x.try_into().unwrap())).collect::<Vec<_>>(), &floats(&expected["mel"])) < 0.02);
    let read = live.read(&bytes(&expected["salience"]));
    let theirs = expected["read"].as_array().unwrap();
    assert_eq!(read.len(), theirs.len());
    for (ours, theirs) in read.iter().zip(theirs) {
        assert!((ours.at - theirs[0].as_f64().unwrap()).abs() < 1e-9);
        assert!((f64::from(ours.pitch.unwrap()) - theirs[1].as_f64().unwrap()).abs() < 0.011);
    }
    assert!(live.look().is_none(), "each moment is read once");
}

#[test]
fn strings_are_heard_the_same() {
    for string in expected()["strings"].as_array().unwrap() {
        let heard = tuned(&bytes(&string["sound"]), 16_000, &tunings()[0], None).unwrap();
        assert_eq!(u64::from(heard.string), string["string"].as_u64().unwrap());
        assert!((heard.cents - string["cents"].as_f64().unwrap()).abs() < 0.11, "{heard:?} {}", string["cents"]);
    }
    assert!(tuned(&[0; 96_000], 48_000, &tunings()[0], None).is_none());
}

/// A melody whose notes last from 0.3 to 0.7 s.
fn melody() -> (Vec<Note>, Melody) {
    let (mut notes, mut start) = (Vec::new(), 0.0);
    for i in 0..60u32 {
        let long = 0.3 + 0.1 * f64::from(i * 7 % 5);
        notes.push(Note { start, end: start + long, pitch: (i * 5 % 9) as f32 - 12.0 });
        start += long;
    }
    (notes.clone(), Melody::new(notes, 0.02, Vec::new()))
}

#[test]
fn a_note_is_set_against_the_melody_in_the_nearest_octave() {
    let (_, melody) = melody();
    assert!((melody.off(Sung { at: 0.1, pitch: 0.4 }).unwrap() - 0.4).abs() < 1e-5);
    assert_eq!(melody.off(Sung { at: 500.0, pitch: 0.0 }), None);
    let contour = Melody::new(Vec::new(), 0.02, vec![None, None, Some(3.0), None]);
    assert_eq!(contour.off(Sung { at: 0.0, pitch: 4.0 }), Some(1.0));
}

#[test]
fn the_headphones_delay_is_told_from_the_singing() {
    let (notes, melody) = melody();
    let sung: Vec<Sung> = (0..2000)
        .filter_map(|i| {
            let at = f64::from(i) / 100.0;
            let note = notes.iter().find(|note| note.start <= at && at < note.end)?;
            Some(Sung { at: at + 0.24, pitch: note.pitch + 0.2 * (f64::from(i) / 7.0).sin() as f32 })
        })
        .collect();
    assert!((melody.delay(&sung).unwrap() - 0.24).abs() < 0.05);
    assert_eq!(melody.delay(&sung[..300]), None);
    let elsewhere: Vec<Sung> = sung.iter().enumerate().map(|(i, s)| Sung { pitch: (i / 37 % 11) as f32, ..*s }).collect();
    assert_eq!(melody.delay(&elsewhere), None);
}

#[test]
fn a_recording_cut_short_is_mended() {
    let path = std::env::temp_dir().join(format!("zong-{}.wav", std::process::id()));
    let path = path.to_str().unwrap();
    let wav = Wav::create(path, 48_000).unwrap();
    wav.write(&[0.0; 24_000]).unwrap();
    wav.write(&[0.5; 24_000]).unwrap();
    drop(wav); // without finish()
    assert_eq!(mend(path).unwrap(), 1.0);
    let bytes = std::fs::read(path).unwrap();
    assert_eq!(u32::from_le_bytes(bytes[40..44].try_into().unwrap()), 96_000);
    assert_eq!(outline(path, 2).unwrap(), [0.0, 1.0]);
    assert!(Wav::create(path, 48_000).is_err(), "never over another take");
    std::fs::remove_file(path).unwrap();
}

/// What rated.py wrote down: of made-up takes, or of those in the file ZONG_RATED names.
fn rated() -> Value {
    match std::env::var("ZONG_RATED") {
        Ok(path) => serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap(),
        Err(_) => serde_json::from_str(include_str!("rated.json")).unwrap(),
    }
}

fn close(ours: f64, theirs: &Value, within: f64) {
    assert!((ours - theirs.as_f64().unwrap()).abs() < within, "{ours} {theirs}");
}

fn text(value: &Value) -> String {
    value.as_str().unwrap().to_owned()
}

fn list<T>(value: &Value, of: impl Fn(&Value) -> T) -> Vec<T> {
    value.as_array().unwrap().iter().map(of).collect()
}

fn heard(value: &Value) -> Heard {
    Heard {
        lines: list(&value["lines"], text),
        words: list(&value["words"], |w| HeardWord {
            text: text(&w[0]),
            start: w[1].as_f64().unwrap(),
            end: w[2].as_f64().unwrap(),
            line: w[3].as_u64().unwrap() as u32,
        }),
        notes: list(&value["notes"], |n| Note { start: n[0].as_f64().unwrap(), end: n[1].as_f64().unwrap(), pitch: n[2].as_f64().unwrap() as f32 }),
        chords: value["chords"].as_array().map(|chords| chords.iter().flat_map(floats).flat_map(f32::to_le_bytes).collect()),
    }
}

#[test]
fn a_voice_rates_the_same() {
    for track in rated()["tracks"].as_array().unwrap() {
        let cents = list(&track["cents"], |x| x.as_f64().unwrap());
        let voiced = list(&track["voiced"], |x| x.as_bool().unwrap());
        let theirs = list(&track["held"], |pair| list(pair, |x| x.as_u64().unwrap() as u32));
        assert_eq!(held(&cents, &voiced, 0.1), theirs);
        let ours = pitch(&cents, &voiced, track["tuning"].as_f64()).unwrap();
        close(ours.off, &track["off"], 1e-3);
        assert_eq!(ours.lean.is_some(), track["lean"].is_f64());
        if let Some(lean) = ours.lean {
            close(lean, &track["lean"], 1e-3);
        }
    }
}

#[test]
fn takes_compare_the_same_with_their_melody() {
    let mut compared = 0;
    for song in rated()["songs"].as_array().unwrap() {
        let original = heard(&song["original"]);
        for take in song["takes"].as_array().unwrap() {
            let (ours, theirs) = (compare(&heard(&take["take"]), &original), &take["comparison"]);
            assert_eq!(ours.is_some(), !theirs.is_null());
            let Some(ours) = ours else { continue };
            assert_eq!((u64::from(ours.shift), ours.by_instrument), (theirs["shift"].as_u64().unwrap(), theirs["by_instrument"].as_bool().unwrap()));
            close(ours.typical, &theirs["typical"], 0.01);
            close(ours.lean, &theirs["where"], 0.01);
            assert_eq!((ours.lines.len(), ours.sung.len()), (theirs["lines"].as_array().unwrap().len(), theirs["sung"].as_array().unwrap().len()));
            for (line, other) in ours.lines.iter().zip(theirs["lines"].as_array().unwrap()) {
                assert_eq!((line.text.as_str(), Some(line.start)), (other["text"].as_str().unwrap(), other["start"].as_f64()));
                close(line.cents, &other["cents"], 0.01);
            }
            for (passage, other) in ours.sung.iter().zip(theirs["sung"].as_array().unwrap()) {
                assert_eq!(
                    (u64::from(passage.line), Some(passage.start), Some(passage.end)),
                    (other["line"].as_u64().unwrap(), other["start"].as_f64(), other["end"].as_f64())
                );
                close(passage.cents, &other["cents"], 0.01);
            }
            compared += 1;
        }
    }
    println!("{compared} takes compared the same");
    assert!(compared > 2);
}

#[test]
fn songs_are_recognized_the_same() {
    let rated = rated();
    let known: Vec<Known> = rated["known"].as_object().unwrap().iter().map(|(title, texts)| Known { title: title.clone(), heard: list(texts, text) }).collect();
    let mut sure = 0;
    for take in rated["matched"].as_array().unwrap() {
        let ours = matches(list(&take["lines"], text), known.clone());
        assert_eq!(ours.sure, take["sure"].as_bool().unwrap());
        for theirs in take["ranked"].as_array().unwrap() {
            close(ours.ranked.iter().find(|song| song.title == theirs[0].as_str().unwrap()).unwrap().score, &theirs[1], 1e-9);
        }
        sure += u32::from(ours.sure);
    }
    println!("{sure} takes recognized, as on the Mac");
    assert!(sure > 0);
}

#[test]
fn scores_are_the_same() {
    for case in rated()["scored"].as_array().unwrap() {
        let (ours, theirs) = (scores(case[0].as_f64(), case[1].as_f64(), case[2].as_f64(), &usual_marks()), &case[3]);
        for (score, name) in [(ours.overall, "overall"), (ours.pitch, "pitch"), (ours.timing, "timing")] {
            assert_eq!(score.is_some(), theirs[name].is_f64());
            if let Some(score) = score {
                close(score, &theirs[name], 1e-9);
            }
        }
    }
}

#[test]
fn a_stereo_recording_keeps_its_sides_and_gives_its_parts_back() {
    let path = std::env::temp_dir().join(format!("zong-sides-{}.wav", std::process::id()));
    let part = path.with_extension("part.wav");
    let long = 2 * 44_100;
    let frames = (0..long).flat_map(|i| [(i % 100 * 200) as i16, -((i % 50 * 300) as i16)]);
    std::fs::write(&path, [vec![0; 44], frames.flat_map(i16::to_le_bytes).collect()].concat()).unwrap();
    let (path, part) = (path.to_str().unwrap(), part.to_str().unwrap());
    head(path, 44_100, 2).unwrap();
    assert_eq!(mend(path).unwrap(), 2.0);

    let listening = Listening::to(path, Playing { start: 0.0, end: 2.0 }).unwrap();
    let piece = listening.piece(0);
    let (left, right) = piece.split_at(piece.len() / 2);
    assert_ne!(left, right);
    // A network that leaves everything in the voice, but half as loud, and says nothing of the others.
    let halved: Vec<u8> = piece.chunks_exact(4).flat_map(|x| (f32::from_le_bytes(x.try_into().unwrap()) / 2.0).to_le_bytes()).collect();
    listening.separated(0, &[vec![0; 3 * piece.len()], halved].concat());
    listening.write(true, part, 44_100).unwrap();
    let voice: Vec<i16> = std::fs::read(part).unwrap()[44..].chunks_exact(2).map(|x| i16::from_le_bytes([x[0], x[1]])).collect();
    assert_eq!(voice.len(), long);
    let mix = |i: usize| ((i % 100 * 200) as f32 - (i % 50 * 300) as f32) / 2.0;
    let middle = (0..long).map(mix).sum::<f32>() / long as f32;
    assert!((0..long).all(|i| (f32::from(voice[i]) - (mix(i) + middle) / 2.0).abs() < 2.0));
    assert!(listening.write(true, part, 44_100).is_err(), "never over another");
    for file in [path, part] {
        std::fs::remove_file(file).unwrap();
    }
}

#[test]
fn a_recording_of_another_song_is_told() {
    let song = |title: &str, words: &str| Known { title: title.into(), heard: vec![words.into()] };
    let songs = || {
        vec![
            song("Harbor", "lanterns swinging over harbor water while captains whistle old forgotten tunes"),
            song("Kitchen", "dancing barefoot across cold kitchen tiles until sunrise burns yellow curtains"),
        ]
    };
    let kitchen = || vec!["dancing barefoot across cold kitchen tiles until sunrise burns yellow curtains".to_owned()];
    assert_eq!(sings_another(kitchen(), "Harbor", true, songs()).unwrap().likeliest.as_deref(), Some("Kitchen"));
    assert!(sings_another(kitchen(), "Kitchen", true, songs()).is_none());
    assert!(sings_another(kitchen(), "Harbor", false, songs()).is_none(), "nothing of yours to compare it with");
}
