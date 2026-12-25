//! What makes a take's rating, and tells its song, once neural networks have read it: shared by the Mac (src/zong, through the
//! Python bindings build.py makes) and the phone app. Then what the phone app alone uses: your pitch as you sing, a guitar's
//! strings and the files takes are recorded in, checked against zong's Python (tests/).

pub mod chords;
mod compare;
mod genius;
pub mod instrument;
mod live;
mod lyrics;
mod mel;
mod melody;
mod rating;
mod sound;
mod spectrum;
mod take;
mod tuner;
mod wav;

pub use compare::{Comparison, Heard, HeardWord, Limits, Line, Passage, Remark, closest, compare, furthest, key, limits, remarks};
pub use genius::{Guess, Hit, guess, plain_title, same_title, searches};
pub use instrument::Instrument;
pub use live::{Live, Peaks, Reading, Window, peaks};
pub use lyrics::{Known, Match, Matches, Said, SaidWord, matches, sung, sure, words};
pub use melody::{Melody, Note, Sung};
pub use rating::{Marks, Pitch, Scores, held, pitch, scores, usual_marks};
pub use take::{Listened, Listening, Playing, heard, playing, playing_in};
pub use tuner::{Tuned, Tuning, tuned, tunings};
pub use wav::{Failed, Wav, mend, outline};

uniffi::setup_scaffolding!();
