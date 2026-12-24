//! Woodshed's window. The work is done by its Python side (src/woodshed/desktop.py), which this starts, and which
//! the page talks to in JSON lines: what the page sends goes to its stdin, and what it says on stdout comes back
//! to the page as "woodshed" events. It stops by itself when its stdin closes, so when the app does.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::collections::VecDeque;
use std::io::{BufRead, BufReader, Write};
use std::process::{ChildStdin, Command, Stdio};
use std::sync::Mutex;
use std::thread;

use serde_json::{json, Value};
use tauri::{AppHandle, Emitter, Manager, State};

/// This checkout's own Python environment, until the app installs one (WOODSHED_PYTHON picks another).
const PYTHON: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/../../.venv/bin/python");
/// Where ffmpeg is found: an app opened from the Finder isn't given these.
const PROGRAMS: &str = "/opt/homebrew/bin:/usr/local/bin";
/// How much of what Python last said on stderr is shown if it stops.
const LAST_WORDS: usize = 12;

#[derive(Default)]
struct Engine(Mutex<Option<ChildStdin>>);

/// Starts Python, or if it's running already (the page was reloaded), has it say everything again.
#[tauri::command]
fn start(app: AppHandle, engine: State<Engine>) -> Result<(), String> {
    let mut stdin = engine.0.lock().unwrap();
    if let Some(running) = stdin.as_mut() {
        return tell(running, &json!({"do": "hello"}));
    }
    let python = std::env::var("WOODSHED_PYTHON").unwrap_or_else(|_| PYTHON.into());
    let path = std::env::var("PATH").unwrap_or_default();
    let mut child = Command::new(&python)
        .args(["-m", "woodshed.desktop"])
        .env("PATH", format!("{PROGRAMS}:{path}"))
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("Can't start Woodshed's Python ({python}): {e}"))?;
    *stdin = child.stdin.take();
    let (stdout, stderr) = (child.stdout.take().unwrap(), child.stderr.take().unwrap());

    let last_words = thread::spawn(move || {
        let mut last = VecDeque::new();
        for line in BufReader::new(stderr).lines().map_while(Result::ok) {
            eprintln!("{line}");
            if last.len() == LAST_WORDS {
                last.pop_front();
            }
            last.push_back(line);
        }
        Vec::from(last).join("\n")
    });
    thread::spawn(move || {
        for line in BufReader::new(stdout).lines().map_while(Result::ok) {
            if let Ok(said) = serde_json::from_str::<Value>(&line) {
                let _ = app.emit("woodshed", said);
            }
        }
        // It only stops by itself with the app: otherwise, something went wrong.
        let _ = child.wait();
        *app.state::<Engine>().0.lock().unwrap() = None;
        let why = last_words.join().unwrap_or_default();
        let _ = app.emit("woodshed", json!({"event": "stopped", "why": why}));
    });
    Ok(())
}

/// Tells Python to do something (see src/woodshed/desktop.py).
#[tauri::command]
fn send(asked: Value, engine: State<Engine>) -> Result<(), String> {
    match engine.0.lock().unwrap().as_mut() {
        Some(stdin) => tell(stdin, &asked),
        None => Err("Woodshed's Python isn't running".into()),
    }
}

fn tell(stdin: &mut ChildStdin, asked: &Value) -> Result<(), String> {
    writeln!(stdin, "{asked}").map_err(|e| e.to_string())
}

fn main() {
    tauri::Builder::default()
        .manage(Engine::default())
        .invoke_handler(tauri::generate_handler![start, send])
        .run(tauri::generate_context!())
        .expect("Woodshed couldn't open its window");
}
