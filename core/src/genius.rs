//! Which song it is, by what Genius finds for its words The apps do the searching.

use crate::lyrics::words;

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
    struct Candidate { title: String, artist: String, id: i64, first: usize, points: usize }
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
