//! How far something long is, to be shown: some of it says how far it is, the rest is guessed from how fast it's gone until now.

use std::sync::Mutex;
use std::time::{Duration, Instant};

const NEARLY: f64 = 0.98; // of a step, which is only over once it says so

/// Something done in steps, each expected to take so many seconds, `whole` in all. It's the shares of it they're that count, not
/// whether it's really as fast. What's told goes from 0 to 1, and never back.
#[derive(uniffi::Object)]
pub struct Course {
    whole: f64,
    began: Instant,
    now: Mutex<Now>,
}

struct Now {
    over: f64,       // seconds expected of the steps over
    part: f64,       // how far the one going on is known to be, from 0 to 1…
    since: Duration, // …and when it was
    pace: f64,       // how many real seconds one that was expected takes
    told: f64,
}

#[uniffi::export]
impl Course {
    #[uniffi::constructor]
    pub fn of(whole: f64) -> Self {
        let now = Now { over: 0.0, part: 0.0, since: Duration::ZERO, pace: 1.0, told: 0.0 };
        Self { whole, began: Instant::now(), now: Mutex::new(now) }
    }

    /// The step going on, of so many seconds, says how far it is, from 0 to 1.
    pub fn at(&self, step: f64, part: f64) {
        self.at_after(self.began.elapsed(), step, part);
    }

    /// It's over: how far it all is.
    pub fn over(&self, step: f64) -> f64 {
        self.over_after(self.began.elapsed(), step)
    }

    /// How far it all is by now.
    pub fn told(&self, step: f64) -> f64 {
        self.told_after(self.began.elapsed(), step)
    }
}

// The same, so long after it began.
impl Course {
    fn at_after(&self, passed: Duration, step: f64, part: f64) {
        let now = &mut *self.now.lock().unwrap();
        if part > now.part {
            now.mark(passed, now.over + step * part);
            now.part = part;
        }
    }

    fn over_after(&self, passed: Duration, step: f64) -> f64 {
        let now = &mut *self.now.lock().unwrap();
        now.over += step;
        now.part = 0.0;
        now.mark(passed, now.over);
        now.tell(now.over / self.whole)
    }

    fn told_after(&self, passed: Duration, step: f64) -> f64 {
        let now = &mut *self.now.lock().unwrap();
        let since = passed.saturating_sub(now.since).as_secs_f64() / now.pace;
        let done = (step * now.part + since).min(step * now.part.max(NEARLY));
        now.tell((now.over + done) / self.whole)
    }
}

impl Now {
    /// So many expected seconds are done.
    fn mark(&mut self, passed: Duration, done: f64) {
        self.since = passed;
        if done > 0.0 {
            self.pace = (passed.as_secs_f64() / done).max(1e-3);
        }
    }

    fn tell(&mut self, share: f64) -> f64 {
        self.told = self.told.max(share.min(1.0));
        self.told
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const fn s(seconds: u64) -> Duration {
        Duration::from_secs(seconds)
    }

    #[test]
    fn a_step_that_says_nothing_is_guessed_from_the_pace() {
        let course = Course::of(100.0);
        assert_eq!(course.told_after(s(10), 20.0), 0.1);
        assert_eq!(course.told_after(s(30), 20.0), 0.196); // it's late: it waits
        assert_eq!(course.over_after(s(40), 20.0), 0.2); // twice as slow as expected
        assert_eq!(course.told_after(s(60), 80.0), 0.3);
    }

    #[test]
    fn a_step_that_says_how_far_it_is_is_believed() {
        let course = Course::of(100.0);
        course.at_after(s(10), 100.0, 0.5); // five times as fast as expected
        assert_eq!(course.told_after(s(10), 100.0), 0.5);
        assert_eq!(course.told_after(s(12), 100.0), 0.6);
        course.at_after(s(12), 100.0, 0.55); // not back
        assert_eq!(course.told_after(s(12), 100.0), 0.6);
        assert_eq!(course.over_after(s(20), 100.0), 1.0);
    }
}
