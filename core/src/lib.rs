//! What the Mac (src/zong, through the Python bindings python.py makes) and the phone app share: once neural networks have heard a
//! take, what makes its rating and tells its song; your pitch as you sing, a song's lines and its tab timed in its recording, a
//! take laid along it, a guitar's strings. Then the files takes are recorded in, which the phone app alone uses.

pub mod chords;
mod compare;
mod course;
mod follow;
mod genius;
pub mod instrument;
mod lines;
mod live;
mod lyrics;
mod mel;
mod melody;
mod rating;
mod sound;
mod spectrum;
mod tab;
mod take;
mod tuner;
mod wav;

pub use compare::{Comparison, Heard, HeardWord, Limits, Line, Passage, Remark, closest, compare, furthest, key, limits, remarks};
pub use follow::{Followed, contour, follow, octaves};
pub use genius::{Guess, Hit, guess, lyrics_in, original, plain_title, same_title, searches};
pub use instrument::Instrument;
pub use lines::{SungLine, SungWord, Syllable, TabSyllable, TabWord, heard_lines, tab_lines, written_lines};
pub use live::{Live, Peaks, Reading, Window, peaks, picture};
pub use lyrics::{Known, Match, Matches, Said, SaidWord, Unlike, matches, sings_another, sung, sure, words};
pub use melody::{Melody, Note, Sung};
pub use rating::{Marks, Pitch, Scores, held, make_sense, pitch, scores, usual_marks};
pub use tab::{Placed, SongsterrSong, SongsterrTrack, TabNote, Track, Unusable, guitar_pro, place, songsterr_found, songsterr_song, songsterr_tracks};
pub use take::{Listened, Listening, Playing, heard, playing, playing_in};
pub use tuner::{Tuned, TunerLimits, Tuning, tuned, tuner_limits, tunings};
pub use wav::{Failed, Wav, head, mend, outline};

uniffi::setup_scaffolding!();
