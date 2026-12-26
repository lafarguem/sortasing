//! Which song it is, by what Genius finds for its words, and its lyrics, in Genius's page of it. The apps do the asking.

use crate::lyrics::words;
use serde_json::Value;

const MOST_SEARCHES: usize = 5;

/// A song Genius found, the best first.
#[derive(Clone, uniffi::Record)]
pub struct Hit {
    pub title: String,
    pub artist: String,
    pub id: i64,
}

#[derive(Clone, Debug, uniffi::Record)]
pub struct Guess {
    pub title: String,
    pub artist: String,
    pub id: i64,
    /// Whether it came first for at least two searches, and more often than any other.
    pub sure: bool,
}

/// What to search for: groups of 6 to 10 words, spread across the take.
#[uniffi::export]
pub fn searches(lines: Vec<String>) -> Vec<String> {
    let mut found: Vec<(Vec<String>, String)> = Vec::new();
    let mut keep = |group: &mut Vec<&str>| {
        let text = group.join(" ");
        group.clear();
        let same = words(&text);
        if !found.iter().any(|(other, _)| *other == same) {
            found.push((same, text));
        }
    };
    let mut group = Vec::new();
    for line in &lines {
        for word in line.split_whitespace() {
            group.push(word);
            if group.len() == 10 {
                keep(&mut group);
            }
        }
        if group.len() >= 6 {
            keep(&mut group);
        }
    }
    let count = found.len();
    if count <= MOST_SEARCHES {
        return found.into_iter().map(|(_, text)| text).collect();
    }
    let place = |i: usize| ((i * (count - 1)) as f64 / (MOST_SEARCHES - 1) as f64).round_ties_even() as usize;
    (0..MOST_SEARCHES).map(|i| found[place(i)].1.clone()).collect()
}

/// The likeliest song, from what each search found.
#[uniffi::export]
pub fn guess(found: Vec<Vec<Hit>>) -> Option<Guess> {
    struct Candidate {
        title: String,
        artist: String,
        id: i64,
        first: usize,
        points: usize,
    }
    let mut candidates: Vec<Candidate> = Vec::new();
    for hits in found {
        // It also has translations, by "Genius English Translations" and others, and playlists.
        let songs = hits.into_iter().filter(|hit| !hit.artist.starts_with("Genius") && hit.artist != "Spotify");
        for (rank, hit) in songs.take(3).enumerate() {
            let title = plain(&hit.title);
            // Covers have the same title: they count together, as whichever came up first.
            let at = candidates.iter().position(|other| same_title(&other.title, &title)).unwrap_or_else(|| {
                candidates.push(Candidate { title, artist: hit.artist.trim().to_owned(), id: hit.id, first: 0, points: 0 });
                candidates.len() - 1
            });
            candidates[at].points += 3 - rank;
            candidates[at].first += usize::from(rank == 0);
        }
    }
    candidates.sort_by_key(|song| std::cmp::Reverse((song.first, song.points)));
    let second = candidates.get(1).map_or(0, |song| song.first);
    let best = candidates.into_iter().next()?;
    Some(Guess { sure: best.first >= 2 && second < best.first, title: best.title, artist: best.artist, id: best.id })
}

#[uniffi::export]
pub fn same_title(a: &str, b: &str) -> bool {
    words(&plain(a)) == words(&plain(b))
}

/// The song that one, as Genius describes it in JSON, is a cover or a live version of. None if it isn't, or if that's of another
/// title: a cover in another language is sung to other words, so it's a song of its own.
#[uniffi::export]
pub fn original(song: &str, title: &str) -> Option<Hit> {
    let song: Value = serde_json::from_str(song).ok()?;
    song["song_relationships"]
        .as_array()?
        .iter()
        .filter(|link| link["relationship_type"] == "cover_of" || link["relationship_type"] == "live_version_of")
        .find_map(|link| {
            let [first] = link["songs"].as_array()?.as_slice() else { return None };
            let hit =
                Hit { title: first["title"].as_str()?.into(), artist: first["primary_artist"]["name"].as_str()?.trim().into(), id: first["id"].as_i64()? };
            same_title(&hit.title, title).then_some(hit)
        })
}

#[uniffi::export]
pub fn plain_title(title: &str) -> String {
    plain(title)
}

/// A title without which version it is: "(Live)", "[2011 Remaster]".
fn plain(title: &str) -> String {
    const VERSIONS: [&str; 9] = ["live", "version", "edit", "mix", "acoustic", "demo", "mono", "stereo", "remaster"];
    let title = title.replace('\u{200b}', "").replace('\u{a0}', " ");
    let (mut kept, mut rest) = (String::new(), title.as_str());
    while let Some(start) = rest.find(['(', '[']) {
        let Some(end) = rest[start..].find([')', ']']).map(|end| start + end) else { break };
        let version = words(&rest[start..end]).iter().any(|word| VERSIONS.contains(&word.as_str()) || word.starts_with("remaster"));
        kept.push_str(&rest[..if version { start } else { end + 1 }]);
        rest = &rest[end + 1..];
    }
    (kept + rest).split_whitespace().collect::<Vec<_>>().join(" ")
}

/// The lyrics in a song's page, line by line, without the headings ("[Chorus]"): the text of the elements marked
/// `data-lyrics-container`, a line ending at each <br>, but for a header and ads marked `data-exclude-from-selection`. None if it has
/// none (an instrumental, or a page written another way).
#[uniffi::export]
pub fn lyrics_in(page: &str) -> Vec<String> {
    #[derive(PartialEq)]
    enum In {
        Lyrics,
        LeftOut,
        Other,
    }

    let mut open = Vec::new(); // each element we're in
    let mut text = String::new();
    let mut rest = page;
    while !rest.is_empty() {
        let reading = open.contains(&In::Lyrics) && !open.contains(&In::LeftOut);
        let Some(tag) = rest.strip_prefix('<').filter(|tag| tag.starts_with(|c: char| c.is_ascii_alphabetic() || matches!(c, '/' | '!' | '?'))) else {
            let first = rest.chars().next().map_or(0, char::len_utf8); // a "<" that opens nothing
            let end = rest[first..].find('<').map_or(rest.len(), |end| first + end);
            if reading {
                text.push_str(&unescaped(&rest[..end]));
            }
            rest = &rest[end..];
            continue;
        };
        if let Some(comment) = tag.strip_prefix("!--") {
            rest = comment.split_once("-->").map_or("", |(_, after)| after);
            continue;
        }
        let end = tag_end(tag);
        let (inside, after) = (&tag[..end], tag.get(end + 1..).unwrap_or_default());
        rest = after;
        let name: String = inside.trim_start_matches('/').chars().take_while(|c| c.is_ascii_alphanumeric()).collect::<String>().to_lowercase();
        if inside.starts_with('/') {
            if !VOID.contains(&name.as_str()) && open.pop() == Some(In::Lyrics) {
                text.push('\n'); // a line doesn't run on into the next container
            }
        } else if name == "br" {
            if reading {
                text.push('\n');
            }
        } else if matches!(name.as_str(), "script" | "style") {
            let closing = format!("</{name}");
            rest = after.find(&closing).map_or("", |at| after[at..].split_once('>').map_or("", |(_, after)| after));
        } else if !inside.starts_with(['!', '?']) && !inside.ends_with('/') && !VOID.contains(&name.as_str()) {
            let marked = |mark: &str| attributes(inside).split_whitespace().any(|name| name.split('=').next() == Some(mark));
            open.push(if marked("data-exclude-from-selection") {
                In::LeftOut
            } else if marked("data-lyrics-container") {
                In::Lyrics
            } else {
                In::Other
            });
        }
    }
    let lines = text.split('\n').map(|line| line.replace('\u{200b}', "").split_whitespace().collect::<Vec<_>>().join(" "));
    let heading = |line: &str| line.strip_prefix('[').and_then(|line| line.strip_suffix(']')).is_some_and(|line| !line.contains(']'));
    lines.filter(|line| !line.is_empty() && !heading(line)).collect()
}

/// Tags that aren't closed.
const VOID: [&str; 14] = ["area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr", "param"];

/// Where a tag's ">" is: not one in quotes.
fn tag_end(tag: &str) -> usize {
    let mut quote = None;
    for (i, c) in tag.char_indices() {
        match (quote, c) {
            (None, '>') => return i,
            (None, '"' | '\'') => quote = Some(c),
            (Some(open), c) if c == open => quote = None,
            _ => {}
        }
    }
    tag.len()
}

/// A tag, without what's in quotes in it.
fn attributes(tag: &str) -> String {
    let mut quote = None;
    tag.chars()
        .filter(|&c| match quote {
            Some(open) => {
                if c == open {
                    quote = None;
                }
                false
            }
            None if matches!(c, '"' | '\'') => {
                quote = Some(c);
                false
            }
            None => true,
        })
        .collect()
}

/// A page's text, its characters written out ("&amp;" is "&").
fn unescaped(text: &str) -> String {
    let (mut plain, mut rest) = (String::new(), text);
    while let Some(start) = rest.find('&') {
        plain.push_str(&rest[..start]);
        rest = &rest[start..];
        let known = rest.find(';').and_then(|end| Some((character(&rest[1..end])?, end)));
        plain.push(known.map_or('&', |(c, _)| c));
        rest = &rest[known.map_or(1, |(_, end)| end + 1)..];
    }
    plain + rest
}

fn character(name: &str) -> Option<char> {
    if let Some(number) = name.strip_prefix('#') {
        let code = number.strip_prefix(['x', 'X']).map_or_else(|| number.parse().ok(), |hex| u32::from_str_radix(hex, 16).ok());
        return code.and_then(char::from_u32);
    }
    Some(match name {
        "amp" => '&',
        "lt" => '<',
        "gt" => '>',
        "quot" => '"',
        "apos" => '\'',
        "nbsp" => '\u{a0}',
        "lsquo" => '‘',
        "rsquo" => '’',
        "ldquo" => '“',
        "rdquo" => '”',
        "hellip" => '…',
        "ndash" => '–',
        "mdash" => '—',
        _ => return None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn hit(title: &str, artist: &str, id: i64) -> Hit {
        Hit { title: title.into(), artist: artist.into(), id }
    }

    #[test]
    fn versions_of_a_song_count_together() {
        let found = vec![
            vec![hit("Harbor Lights (Live at Home)", "The Coverers", 2), hit("Gravel Road", "Someone", 3)],
            vec![hit("Harbor Lights (Traduction)", "Genius Traductions", 9), hit("Harbor Lights [2011 Remaster]", "The Originals", 1)],
            vec![hit("Gravel Road", "Someone", 3)],
        ];
        let song = guess(found.clone()).unwrap();
        assert_eq!((song.title.as_str(), song.artist.as_str(), song.id, song.sure), ("Harbor Lights", "The Coverers", 2, true));
        assert!(!guess(found[2..].to_vec()).unwrap().sure && guess(vec![vec![]]).is_none());
        assert_eq!(plain("Song (For You) (Acoustic)"), "Song (For You)");
    }

    #[test]
    fn a_take_is_searched_for_by_what_it_repeats_least() {
        let line = |n: usize| format!("this is the line number {n} of a song");
        assert_eq!(searches(vec![line(1), line(1), "oh oh".into()]), [line(1)]);
        assert_eq!(searches((0..20).map(line).collect()), [0, 5, 10, 14, 19].map(line));
    }
}
