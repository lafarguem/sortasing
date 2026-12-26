//! What a Guitar Pro file holds (.gp, from Guitar Pro 7 on): a zip, with the score in it as XML.

use super::{Beat, Part, Repeat, Score, Tempo, Track, Unusable, played, unusable};
use roxmltree::{Document, Node};
use std::{
    collections::HashMap,
    io::{Cursor, Read},
};

const SCORE: &str = "Content/score.gpif";
const LARGEST: u64 = 256 << 20; // bytes, once out of the zip

/// The tracks of a file, given whole.
#[uniffi::export]
pub fn guitar_pro(file: &[u8]) -> Result<Vec<Track>, Unusable> {
    let unread = || unusable("it isn't a Guitar Pro file Zong can read (a .gp, from Guitar Pro 7 or later)");
    let text = unzipped(file).ok_or_else(unread)?;
    let document = Document::parse(&text).map_err(|_| unread())?;
    let score = document.root_element();
    let masters: Vec<Node> = child(score, "MasterBars").into_iter().flat_map(|all| all.children()).filter(Node::is_element).collect();
    if masters.iter().any(|bar| child(*bar, "AlternateEndings").is_some() || child(*bar, "Directions").is_some()) {
        return Err(unusable("its score has alternate endings or jumps, which aren't followed"));
    }
    let wrong = || unusable("its score isn't written the way Guitar Pro 7 writes it");
    let repeats: Vec<Repeat> = masters.iter().map(|bar| repeat(*bar)).collect::<Option<_>>().ok_or_else(wrong)?;
    let order = played(&repeats)?;
    read(score, &masters, order).ok_or_else(wrong)?.tracks()
}

fn unzipped(file: &[u8]) -> Option<String> {
    let mut archive = zip::ZipArchive::new(Cursor::new(file)).ok()?;
    let mut text = String::new();
    archive.by_name(SCORE).ok()?.take(LARGEST).read_to_string(&mut text).ok()?;
    Some(text)
}

fn child<'a, 'b>(node: Node<'a, 'b>, name: &str) -> Option<Node<'a, 'b>> {
    node.children().find(|child| child.has_tag_name(name))
}

fn text<'a>(node: Node<'a, '_>, name: &str) -> Option<&'a str> {
    child(node, name).map(|child| child.text().unwrap_or_default().trim())
}

fn repeat(bar: Node) -> Option<Repeat> {
    let Some(repeat) = child(bar, "Repeat") else { return Some(Repeat::default()) };
    let plays = if repeat.attribute("end") == Some("true") {
        repeat.attribute("count").filter(|count| !count.is_empty()).map_or(Some(2), |count| count.parse().ok())?
    } else {
        0
    };
    Some(Repeat { starts: repeat.attribute("start") == Some("true"), plays, endings: Vec::new() })
}

fn read(score: Node, masters: &[Node], order: Vec<usize>) -> Option<Score> {
    let by_id = |kind: &str| -> Option<HashMap<&str, Node>> {
        child(score, kind).map(|all| all.children().filter_map(|node| Some((node.attribute("id")?, node))).collect())
    };
    let (bars, voices, beats, notes, rhythms) = (by_id("Bars")?, by_id("Voices")?, by_id("Beats")?, by_id("Notes")?, by_id("Rhythms")?);
    let mut lengths = Vec::new();
    for bar in masters {
        let (count, unit) = text(*bar, "Time")?.split_once('/')?;
        lengths.push(count.parse::<f64>().ok()? * 4.0 / unit.parse::<f64>().ok().filter(|unit| *unit > 0.0)?);
    }
    let mut tempos = Vec::new();
    for change in child(score, "MasterTrack")?.descendants().filter(|node| node.has_tag_name("Automation")) {
        if text(change, "Type") == Some("Tempo") {
            let at = text(change, "Position").filter(|at| !at.is_empty()).map_or(Some(0.0), |at| at.parse().ok())?;
            tempos.push(Tempo { bar: text(change, "Bar")?.parse().ok()?, at, bpm: bpm(text(change, "Value")?)? });
        }
    }
    let read_beat = |beat: Node| -> Option<Beat> {
        let sounding = text(beat, "Notes").unwrap_or_default().split_whitespace().map(|id| notes.get(id).copied()).collect::<Option<Vec<_>>>()?;
        let mut highest: Option<(i32, Node)> = None;
        for note in sounding {
            for property in note.descendants().filter(|node| node.has_tag_name("Property") && node.attribute("name") == Some("Midi")) {
                let pitch = text(property, "Number")?.parse().ok()?;
                if highest.is_none_or(|(other, _)| pitch > other) {
                    highest = Some((pitch, note));
                }
            }
        }
        let tied = highest.and_then(|(_, note)| child(note, "Tie")).is_some_and(|tie| tie.attribute("destination") == Some("true"));
        let rhythm = rhythms.get(child(beat, "Rhythm")?.attribute("ref")?)?;
        Some(Beat { length: length(*rhythm)?, pitch: highest.map(|(pitch, _)| pitch), tied, syllable: None })
    };
    let read_bar = |track: usize, bar: &Node| -> Option<Vec<Beat>> {
        let bar = bars.get(text(*bar, "Bars")?.split_whitespace().nth(track)?)?;
        let Some(voice) = text(*bar, "Voices")?.split_whitespace().find(|voice| *voice != "-1") else { return Some(Vec::new()) };
        let beats = text(*voices.get(voice)?, "Beats")?.split_whitespace().map(|id| beats.get(id).copied()).collect::<Option<Vec<_>>>()?;
        beats.into_iter().filter(|beat| child(*beat, "GraceNotes").is_none()).map(read_beat).collect() // those take no time
    };
    let mut parts = Vec::new();
    for (number, track) in child(score, "Tracks")?.children().filter(Node::is_element).enumerate() {
        let name = text(track, "Name").filter(|name| !name.is_empty()).map_or_else(|| format!("Track {}", number + 1), str::to_owned);
        parts.push(Part { name, bars: masters.iter().map(|bar| read_bar(number, bar)).collect::<Option<_>>()?, sung: false });
    }
    Some(Score { lengths, tempos, order, parts })
}

/// In quarter notes a minute: it's written as beats a minute, and what a beat is.
fn bpm(value: &str) -> Option<f64> {
    let (beats, unit) = value.split_once(' ').unwrap_or((value, "2"));
    let unit = match unit.trim() {
        "1" => 0.5,
        "3" => 1.5,
        "4" => 2.0,
        "5" => 3.0,
        _ => 1.0,
    };
    beats.parse::<f64>().ok().filter(|beats| *beats > 0.0).map(|beats| beats * unit)
}

/// A rhythm's length, in quarter notes.
fn length(rhythm: Node) -> Option<f64> {
    let plain = match text(rhythm, "NoteValue")? {
        "Whole" => 4.0,
        "Half" => 2.0,
        "Quarter" => 1.0,
        "Eighth" => 0.5,
        "16th" => 0.25,
        "32nd" => 0.125,
        "64th" => 0.0625,
        "128th" => 0.03125,
        _ => return None,
    };
    let number = |node: Node, name: &str| node.attribute(name)?.parse::<i32>().ok();
    let dots = child(rhythm, "AugmentationDot").map_or(0, |dot| number(dot, "count").unwrap_or(1));
    let tuplet = child(rhythm, "PrimaryTuplet")
        .map_or(Some(1.0), |tuplet| Some(f64::from(number(tuplet, "den")?) / f64::from(number(tuplet, "num").filter(|num| *num > 0)?)))?;
    Some(plain * (2.0 - 0.5f64.powi(dots)) * tuplet)
}
