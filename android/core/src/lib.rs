//! What the phone app works out by itself: your pitch as you sing, a guitar's strings, how a melody goes, and the files
//! takes are recorded in. It does what zong's Python does on the Mac, and is checked against it (tests/).

pub mod chords;
mod compare;
pub mod instrument;
mod live;
mod lyrics;
mod mel;
mod melody;
mod rating;
mod sound;
mod spectrum;
mod tuner;
mod wav;

pub use compare::{Comparison, Heard, HeardWord, Line, Passage, compare};
pub use live::{Live, Reading, Window};
pub use lyrics::{Known, Match, Matches, matches};
pub use melody::{Melody, Note, Sung};
pub use rating::{Pitch, Scores, held, pitch, scores};
pub use tuner::{Tuned, Tuning, tuned, tunings};
pub use wav::{Failed, Wav, mend, outline};

uniffi::setup_scaffolding!();
