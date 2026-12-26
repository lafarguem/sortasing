//! The lines shown while a song plays, each word timed in its original: as heard in it, as a tab writes them under
//! its notes, or as the lyrics are written (src/zong/along.py tells how they were tried).

use crate::{
    compare::{Heard, likeness},
    lyrics::words,
    rating::hundredths,
};
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};

const SAME_WORD: f64 = 0.7; // how alike a written word and a heard one must be to be the same word
// Of the words heard in a recording, how many its written lyrics must have, to be its own: on 9 songs, Genius's had
// 56 to 100% of them (85% overall), and another song's 18% at most.
const MIN_HEARD: f64 = 0.35;
const WORD_SECONDS: f64 = 0.4; // a written word nobody heard is given this long, next to one that was…
const APART: f64 = 1.0; // a line's words on a tab's notes this far (s) from where they were heard: the tab's have slid, there
const AROUND: f64 = 4.0; // …the same word being looked for this long before and after its note
const SLOWEST: f64 = 1.5; // …and whole lines nobody heard are only kept where there's from FASTEST to this long a word
const FASTEST: f64 = 0.15;
const LINE_REST: f64 = 1.5; // a rest this long (s) between a tab's words ends a line
const I_REST: f64 = 0.15; // …and one this long before an "I" does, a few words in

/// A line, and when it's sung.
#[derive(Clone, Debug, uniffi::Record)]
pub struct SungLine {
    pub text: String,
    pub start: f64,
    pub end: f64,
    pub words: Vec<SungWord>,
}

#[derive(Clone, Debug, uniffi::Record)]
pub struct SungWord {
    pub text: String,
    pub start: f64,
    pub end: f64,
    /// How much of it is sung as its syllables come. Empty when it's sung at once.
    pub syllables: Vec<Syllable>,
}

/// So many of a word's letters are sung since then.
#[derive(Clone, Copy, Debug, uniffi::Record)]
pub struct Syllable {
    pub letters: u32,
    pub since: f64,
}

/// A word a tab writes under its notes, timed in the recording.
#[derive(Clone, Debug, uniffi::Record)]
pub struct TabWord {
    pub text: String,
    pub start: f64,
    pub end: f64,
    /// Its syllables, when it has several, each on a note of its own.
    pub syllables: Vec<TabSyllable>,
}

#[derive(Clone, Debug, uniffi::Record)]
pub struct TabSyllable {
    pub text: String,
    pub start: f64,
}

/// The lines heard in a recording.
#[uniffi::export]
pub fn heard_lines(heard: &Heard) -> Vec<SungLine> {
    let mut found: BTreeMap<u32, SungLine> = BTreeMap::new();
    for word in &heard.words {
        let Some(text) = heard.lines.get(word.line as usize) else { continue };
        add(found.entry(word.line).or_insert_with(|| line(text, word.start, word.end)), &word.text, word.start, word.end, Vec::new());
    }
    found.into_values().collect()
}

fn line(text: &str, start: f64, end: f64) -> SungLine {
    SungLine { text: text.into(), start, end, words: Vec::new() }
}

fn add(line: &mut SungLine, text: &str, start: f64, end: f64, syllables: Vec<Syllable>) {
    line.end = line.end.max(end);
    line.words.push(SungWord { text: text.into(), start, end, syllables });
}

/// The words a tab writes, each on its note, for a song with no lyrics as written. The tab doesn't say where its lines end: one
/// starts at a capital (an "I" only after a rest, a few words into a line), or after a rest.
#[uniffi::export]
pub fn tab_lines(sung: Vec<TabWord>) -> Vec<SungLine> {
    let mut found: Vec<SungLine> = Vec::new();
    let mut ended = None;
    for word in &sung {
        let spans = spans(&word.text); // the words shown in it ("Burn...how" is two)
        let Some(first) = spans.first() else { continue };
        let rest = ended.map_or(0.0, |end| word.start - end);
        let is_i = *first == "I" || first.starts_with("I'") || first.starts_with("I’");
        let capital = first.starts_with(char::is_uppercase) && (!is_i || rest >= I_REST && found.last().is_some_and(|line| line.words.len() >= 4)); // "I" is in lines, but starts some
        if found.is_empty() || capital || rest >= LINE_REST {
            found.push(line("", word.start, word.end));
        }
        let line = found.last_mut().expect("there's one, just made if need be");
        line.text = format!("{} {}", line.text, word.text).trim().into();
        ended = Some(word.end);
        let syllables = if let [span] = spans[..] {
            let parts: Vec<(usize, f64)> = word.syllables.iter().map(|part| (letters(&part.text), part.start)).collect();
            lit(letters(span), &parts)
        } else {
            Vec::new()
        };
        for span in spans {
            add(line, span, word.start, word.end, syllables.clone());
        }
    }
    found
}

fn letters(text: &str) -> usize {
    text.chars().filter(|c| c.is_alphanumeric()).count()
}

/// The words in a text, as they're shown: with the apostrophes inside them.
fn spans(text: &str) -> Vec<&str> {
    let chars: Vec<(usize, char)> = text.char_indices().collect();
    let within = |i: usize| chars.get(i).is_some_and(|(_, c)| c.is_alphanumeric());
    let (mut found, mut i) = (Vec::new(), 0);
    while i < chars.len() {
        if !within(i) {
            i += 1;
            continue;
        }
        let start = chars[i].0;
        while within(i) || matches!(chars.get(i), Some((_, '\'' | '’'))) && within(i + 1) {
            i += 1;
        }
        found.push(&text[start..chars.get(i).map_or(text.len(), |(at, _)| *at)]);
    }
    found
}

/// The word as it's compared, and its line.
struct Written {
    word: String,
    line: usize,
}

struct Noted<'a> {
    word: String,
    tab: &'a TabWord,
}

/// A song's lyrics as written, line by line, timed: each word at the time the same word was heard in the recording, and those
/// nobody heard in between the ones around them. With the words a tab writes, a word is rather timed by the note it's written on,
/// as that's where its block is drawn, and syllable by syllable. The heard words stay for what the tab doesn't write, moved by
/// how far apart the two usually are, and for a line where the tab is off (APART). None if they aren't this recording's lyrics:
/// too few of its heard words are in them, and of the tab's.
#[uniffi::export]
pub fn written_lines(text: Vec<String>, heard: &Heard, sung: Vec<TabWord>) -> Option<Vec<SungLine>> {
    let theirs: Vec<Written> = text.iter().enumerate().flat_map(|(line, text)| words(text).into_iter().map(move |word| Written { word, line })).collect();
    let tab: Vec<Noted> = sung.iter().map(|tab| Noted { word: words(&tab.text).concat(), tab }).filter(|noted| !noted.word.is_empty()).collect();
    let written: Vec<&str> = theirs.iter().map(|w| w.word.as_str()).collect();
    let was_heard = same_words(&written, &heard.words.iter().map(|w| w.text.as_str()).collect::<Vec<_>>());
    let on_notes = same_words(&written, &tab.iter().map(|w| w.word.as_str()).collect::<Vec<_>>());
    let enough = |pairs: &[(usize, usize)], of: usize| of > 0 && pairs.len() as f64 >= MIN_HEARD * of as f64;
    if !enough(&was_heard, heard.words.len()) && !enough(&on_notes, tab.len()) {
        return None;
    }
    let timing = Timing { text: &text, theirs, heard, tab, was_heard: was_heard.into_iter().collect() };
    let mut by_ear = HashSet::new(); // the lines not timed by their notes
    loop {
        let noted: BTreeMap<usize, usize> = on_notes.iter().copied().filter(|(i, _)| !by_ear.contains(&timing.theirs[*i].line)).collect();
        let (lines, rushed) = timing.lines(noted);
        if rushed.is_empty() {
            return Some(lines);
        }
        by_ear.extend(rushed);
    }
}

struct Timing<'a> {
    text: &'a [String],
    theirs: Vec<Written>,
    heard: &'a Heard,
    tab: Vec<Noted<'a>>,
    was_heard: HashMap<usize, usize>, // which of the words heard each written one is
}

type Times = Vec<Option<(f64, f64)>>;

impl Timing<'_> {
    /// The lines, `noted` being the words on a tab's notes, and those of them that go by faster than they can be sung: their
    /// notes say one thing, the words heard around them another.
    fn lines(&self, mut noted: BTreeMap<usize, usize>) -> (Vec<SungLine>, Vec<usize>) {
        let apart = self.settle(&mut noted);
        let mut times: Times = vec![None; self.theirs.len()];
        let mut syllables: HashMap<usize, Vec<Syllable>> = HashMap::new();
        for (&i, &j) in &noted {
            let Noted { word, tab } = &self.tab[j];
            times[i] = Some((tab.start, tab.end));
            if *word == self.theirs[i].word {
                // the very word, not one like it ("outta" for "out"): its syllables are its own
                let parts: Vec<(usize, f64)> = tab.syllables.iter().map(|part| (words(&part.text).concat().chars().count(), part.start)).collect();
                syllables.insert(i, lit(word.chars().count(), &parts));
            }
        }
        self.by_ear(&mut times, &noted, apart);
        self.fill(&mut times, &noted, apart);
        let mut found: BTreeMap<usize, SungLine> = BTreeMap::new();
        for (i, (Written { word, line: n }, time)) in self.theirs.iter().zip(times).enumerate() {
            let Some((start, end)) = time else { continue };
            add(found.entry(*n).or_insert_with(|| line(&self.text[*n], start, end)), word, start, end, syllables.remove(&i).unwrap_or_default());
        }
        let is_rushed = |line: &SungLine| line.words.len() > 1 && line.end - line.start < FASTEST * line.words.len() as f64;
        let rushed = noted.keys().map(|&i| self.theirs[i].line).filter(|n| found.get(n).is_some_and(is_rushed)).collect();
        // A line is shown whole, so one with words that couldn't be timed (its start, before anything heard) is left out.
        let whole = |n: usize, line: &SungLine| self.theirs.iter().filter(|w| w.line == n).count() == line.words.len();
        (found.into_iter().filter(|(n, line)| whole(*n, line) && !is_rushed(line)).map(|(_, line)| line).collect(), rushed)
    }

    /// How much after the words heard their notes usually are. The lines whose notes are far from there are left without them: a
    /// syllable too many or too few before them, and the tab's words have slid along its notes.
    fn settle(&self, noted: &mut BTreeMap<usize, usize>) -> f64 {
        // The same word is on a note and was heard: the heard one of that text nearest the note, a few seconds around.
        // (Not the one laid along the same written word: where a line is written more times than it's sung, the notes
        // and the words heard may be laid along different ones of them.)
        let heard = &self.heard.words;
        let near: Vec<Option<f64>> = self
            .tab
            .iter()
            .map(|Noted { word, tab }| {
                let at = |time: f64| heard.partition_point(|w| w.start < time);
                let around = heard.get(at(tab.start - AROUND)..at(tab.start + AROUND)).unwrap_or_default();
                around.iter().filter(|w| w.text == *word).map(|w| tab.start - w.start).min_by(|a, b| a.abs().total_cmp(&b.abs()))
            })
            .collect();
        let mut both: Vec<f64> = near.iter().flatten().copied().filter(|gap| gap.abs() < APART).collect();
        both.sort_by(f64::total_cmp);
        let apart = both.get(both.len() / 2).copied().unwrap_or(0.0);
        let mut off: HashMap<usize, Vec<f64>> = HashMap::new();
        for (&i, &j) in &*noted {
            if let Some(near) = near[j] {
                off.entry(self.theirs[i].line).or_default().push((near - apart).abs());
            }
        }
        noted.retain(|&i, _| {
            off.get_mut(&self.theirs[i].line).is_none_or(|off| {
                off.sort_by(f64::total_cmp);
                off[(off.len() - 1) / 2] <= APART // even on one word's say, if no other says otherwise
            })
        });
        apart
    }

    /// The words heard time what the tab doesn't write: not a word heard where the tab has a note with a word, as that's the
    /// word sung there, whichever written word each was laid along.
    fn by_ear(&self, times: &mut Times, noted: &BTreeMap<usize, usize>, apart: f64) {
        let mut following = vec![None; times.len()]; // the start of the next word timed by its note
        for i in (1..times.len()).rev() {
            following[i - 1] = times[i].map_or(following[i], |(start, _)| Some(start));
        }
        let mut trusted: Vec<f64> = noted.values().map(|&j| self.tab[j].tab.start).collect();
        trusted.sort_by(f64::total_cmp);
        let mut latest = f64::NEG_INFINITY;
        for i in 0..times.len() {
            if let (None, Some(&j)) = (times[i], self.was_heard.get(&i)) {
                let (start, end) = (self.heard.words[j].start + apart, self.heard.words[j].end + apart);
                let next = trusted.get(trusted.partition_point(|&time| time < start - APART));
                if next.is_none_or(|&next| next > start + APART) && start >= latest && following[i].is_none_or(|next| start <= next) {
                    times[i] = Some((hundredths(start), hundredths(following[i].map_or(end, |next| end.min(next)))));
                }
            }
            if let Some((start, _)) = times[i] {
                latest = start;
            }
        }
    }

    /// Times each stretch of words nobody heard, between two that were.
    fn fill(&self, times: &mut Times, noted: &BTreeMap<usize, usize>, apart: f64) {
        // Sung, but as no written word: what a line misheard all through was heard as, or written as in the tab.
        let on_notes: HashSet<usize> = noted.values().copied().collect();
        let laid: HashSet<usize> = self.was_heard.values().copied().collect();
        let unnoted: Vec<(f64, f64)> = self.tab.iter().enumerate().filter(|(j, _)| !on_notes.contains(j)).map(|(_, w)| (w.tab.start, w.tab.end)).collect();
        let unmatched: Vec<(f64, f64)> =
            self.heard.words.iter().enumerate().filter(|(j, _)| !laid.contains(j)).map(|(_, w)| (w.start + apart, w.end + apart)).collect();
        let line = |k: usize| self.theirs[k].line;
        let count = times.len();
        let mut at = 0;
        while at < count {
            if times[at].is_some() {
                at += 1;
                continue;
            }
            let end = (at..count).find(|&k| times[k].is_some()).unwrap_or(count);
            // The end of the line before them comes right after its last heard word, the start of the line after them
            // right before its first. Whole lines in between are sung where other words were heard meanwhile (the
            // line, misheard all through); failing any, they share what time is left, if it's a time to sing them in.
            let head = (at..end).find(|&k| at == 0 || line(k) != line(at - 1)).unwrap_or(end);
            let tail = (head..end).rev().find(|&k| end == count || line(k) != line(end)).map_or(head, |k| k + 1);
            let mut low = at.checked_sub(1).and_then(|k| times[k]).map(|(_, end)| end);
            let mut high = times.get(end).copied().flatten().map(|(start, _)| start);
            if let Some(from) = low.filter(|_| head > at) {
                let many = (head - at) as f64;
                let inside = high.filter(|_| tail == head && line(end) == line(at - 1)); // one line
                let reach = inside.map_or(from + WORD_SECONDS * many, |high| high.min(from + SLOWEST * many));
                let reach = high.map_or(reach, |high| reach.min(high));
                spread(&mut times[at..head], from, reach);
                low = Some(reach);
            }
            if let Some(to) = high.filter(|_| end > tail) {
                let since = (to - WORD_SECONDS * (end - tail) as f64).max(low.unwrap_or(0.0));
                spread(&mut times[tail..end], since, to);
                high = Some(since);
            }
            if let (true, Some(low), Some(high)) = (tail > head, low, high) {
                let many = tail - head;
                let among = |words: &[(f64, f64)]| -> Vec<(f64, f64)> { words.iter().copied().filter(|w| low <= w.0 && w.1 <= high).collect() };
                let mut others = among(&unnoted);
                if others.is_empty() {
                    others = among(&unmatched);
                }
                let (from, to) = others.first().map_or((low, high), |w| (w.0, others.iter().map(|w| w.1).fold(f64::MIN, f64::max)));
                // With a tab's words, a line that's neither on its notes nor heard isn't sung there: one written
                // more times than its singer sings it (13 "Fall back into place" for 8), say.
                let fits = if others.is_empty() { self.tab.is_empty() && to - from <= SLOWEST * many as f64 } else { many <= 2 * others.len() + 2 };
                if fits && FASTEST * many as f64 <= to - from {
                    // not 17 written "woah"s on the 2 heard
                    spread(&mut times[head..tail], from, to);
                }
            }
            at = end;
        }
    }
}

/// How many of a word's letters are sung once each of its syllables starts, from the syllables' own lengths, or, written another
/// way than the word, in proportion. Empty for one syllable.
fn lit(letters: usize, parts: &[(usize, f64)]) -> Vec<Syllable> {
    if parts.len() < 2 || letters < parts.len() {
        return Vec::new();
    }
    let total = parts.iter().map(|(length, _)| length).sum::<usize>().max(1);
    let mut so_far = 0;
    parts
        .iter()
        .enumerate()
        .map(|(k, &(length, since))| {
            so_far += length;
            let share = ((letters * so_far) as f64 / total as f64).round_ties_even() as usize;
            let left = parts.len() - 1 - k;
            Syllable { letters: if left == 0 { letters } else { share.min(letters - left).max(k + 1) } as u32, since }
        })
        .collect()
}

/// Gives these words equal shares of the time from `low` to `high`.
fn spread(times: &mut [Option<(f64, f64)>], low: f64, high: f64) {
    let many = times.len() as f64;
    for (k, time) in times.iter_mut().enumerate() {
        let at = |k: usize| hundredths(low + (high - low) * k as f64 / many);
        *time = Some((at(k), at(k + 1)));
    }
}

/// Which written word is which heard one, the two texts laid along each other from start to end (a global alignment: a word
/// matching scores up to 2, a word left out on either side costs 1). A pair is only kept next to another one: alone among words
/// left out, it's a chance meeting of two "the"s.
fn same_words(theirs: &[&str], heard: &[&str]) -> Vec<(usize, usize)> {
    #[derive(Clone, Copy, PartialEq)]
    enum Move {
        Both,
        Written,
        Heard,
    }

    let vocabulary: BTreeSet<&str> = heard.iter().copied().collect();
    let mut alike: HashMap<&str, Vec<f64>> = HashMap::new();
    for word in theirs {
        alike.entry(word).or_insert_with(|| {
            let known: HashMap<&str, f64> = vocabulary.iter().map(|other| (*other, likeness(word, other))).collect();
            heard.iter().map(|other| known[other]).map(|like| if like >= SAME_WORD { like } else { 0.0 }).collect()
        });
    }
    let (n, m) = (theirs.len(), heard.len());
    let mut moves = vec![Move::Both; n * m];
    let mut above: Vec<f64> = (0..=m).map(|j| -(j as f64)).collect();
    for i in 0..n {
        let like = &alike[theirs[i]];
        let mut row = vec![-(i as f64) - 1.0; m + 1];
        for j in 0..m {
            let both = above[j] + if like[j] > 0.0 { 2.0 * like[j] } else { -1.0 };
            let mut best = (both, Move::Both);
            for (score, how) in [(above[j + 1] - 1.0, Move::Written), (row[j] - 1.0, Move::Heard)] {
                if score > best.0 {
                    best = (score, how);
                }
            }
            (row[j + 1], moves[i * m + j]) = best;
        }
        above = row;
    }
    let (mut pairs, mut i, mut j) = (Vec::new(), n, m);
    while i > 0 && j > 0 {
        let how = moves[(i - 1) * m + j - 1];
        i -= usize::from(how != Move::Heard);
        j -= usize::from(how != Move::Written);
        if how == Move::Both && alike[theirs[i]][j] > 0.0 {
            pairs.push((i, j));
        }
    }
    pairs.reverse();
    let near = |a: (usize, usize), b: (usize, usize)| b.0 - a.0 <= 3 && b.1 - a.1 <= 3;
    let kept = |k: usize| k > 0 && near(pairs[k - 1], pairs[k]) || k + 1 < pairs.len() && near(pairs[k], pairs[k + 1]);
    (0..pairs.len()).filter(|&k| kept(k)).map(|k| pairs[k]).collect()
}
