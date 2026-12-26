//! Zong's window. The work is done by its Python side (src/zong/desktop.py), which this installs
//! (install.rs) and starts, and which the page talks to in JSON lines: what the page sends goes to its stdin, and
//! what it says on stdout comes back to the page as "zong" events. It stops by itself when its stdin closes, so
//! when the app does.
//!
//! This adds a few events of its own: "install" (first: nothing is installed yet; else an update needs other
//! packages), "installing" (doing), "installed", "install-failed" (why), and "stopped" (Python did: why, and
//! whether that was asked, by restart()).

use std::collections::VecDeque;
use std::ffi::OsStr;
use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::thread;

use serde_json::{json, Value};
use tauri::{AppHandle, Emitter, Manager, RunEvent, State};

mod install;
use install::{Installation, Working};

/// Run by `tauri dev`: this checkout's own Python, with the ffmpeg on your PATH.
const CHECKOUT_PYTHON: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/../../.venv/bin/python");
const RELEASE: &str = "https://github.com/lafarguem/zong/releases/latest";
/// How much of what Python last said on stderr is shown if it stops.
const LAST_WORDS: usize = 12;

#[derive(Default)]
struct Engine(Mutex<Option<ChildStdin>>);

#[derive(Default)]
struct Installing(AtomicBool);

fn say(app: &AppHandle, said: Value) {
    let _ = app.emit("zong", said);
}

/// Python, ready to run; None if it has to be installed first. ZONG_PYTHON picks another than the app's.
fn python(app: &AppHandle) -> Result<Option<Command>, String> {
    if let Ok(chosen) = std::env::var("ZONG_PYTHON") {
        return Ok(Some(Command::new(chosen)));
    }
    if tauri::is_dev() {
        return Ok(Some(Command::new(CHECKOUT_PYTHON)));
    }
    let installation = Installation::of(app)?;
    if installation.is_current()? {
        return Ok(Some(installation.python()));
    }
    say(
        app,
        json!({"event": "install", "first": installation.is_first()}),
    );
    Ok(None)
}

/// Starts Python, or if it's running already (the page was reloaded), has it say everything again.
#[tauri::command]
fn start(app: AppHandle, engine: State<Engine>) -> Result<(), String> {
    let mut stdin = engine.0.lock().unwrap();
    if let Some(running) = stdin.as_mut() {
        return tell(running, &json!({"do": "hello"}));
    }
    let Some(mut python) = python(&app)? else {
        return Ok(());
    };
    // What it installs by itself (src/zong/ytdlp.py), and which version of the app this is.
    if let (Ok(data), Ok(program)) = (app.path().app_data_dir(), std::env::current_exe()) {
        let uv = program.with_file_name("uv");
        if uv.exists() {
            python.env("ZONG_DATA", data).env("ZONG_UV", uv);
        }
    }
    let mut child = python
        .env(
            "ZONG_APP_VERSION",
            app.package_info().version.to_string(),
        )
        .args(["-m", "zong.desktop"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("Can't start Zong's Python: {e}"))?;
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
                if let (Some("ready"), Some(library)) =
                    (said["event"].as_str(), said["library"].as_str())
                {
                    // The page may play what's in the library, and read nothing else on this Mac
                    // but what you add.
                    let library = PathBuf::from(library);
                    let scope = app.asset_protocol_scope();
                    let _ = scope.allow_directory(library.join(".incoming"), false); // hidden: said apart
                    let _ = scope.allow_directory(library, true);
                }
                say(&app, said);
            }
        }
        // It only stops by itself with the app: otherwise, something went wrong.
        let _ = child.wait();
        let asked = app.state::<Engine>().0.lock().unwrap().take().is_none();
        let why = last_words.join().unwrap_or_default();
        say(
            &app,
            json!({"event": "stopped", "why": why, "asked": asked}),
        );
    });
    Ok(())
}

/// Has Python stop once it's finished what it's doing: "stopped" says when it can be started again.
#[tauri::command]
fn restart(engine: State<Engine>) {
    engine.0.lock().unwrap().take();
}

/// Installs what "install" said is needed.
#[tauri::command]
fn install(app: AppHandle, installing: State<Installing>) -> Result<(), String> {
    if installing.0.swap(true, Ordering::SeqCst) {
        return Ok(()); // the page was reloaded meanwhile
    }
    thread::spawn(move || {
        let done = Installation::of(&app).and_then(|installation| {
            installation.install(&app.state::<Working>(), |doing| {
                say(&app, json!({"event": "installing", "doing": doing}))
            })
        });
        app.state::<Installing>().0.store(false, Ordering::SeqCst);
        match done {
            Ok(()) => say(&app, json!({"event": "installed"})),
            Err(why) => say(&app, json!({"event": "install-failed", "why": why})),
        }
    });
    Ok(())
}

/// Tells Python to do something (see src/zong/desktop.py).
#[tauri::command]
fn send(asked: Value, engine: State<Engine>) -> Result<(), String> {
    match engine.0.lock().unwrap().as_mut() {
        Some(stdin) => tell(stdin, &asked),
        None => Err("Zong's Python isn't running".into()),
    }
}

/// Asks for files with one of these `extensions`, or without any, for a folder, in macOS's own dialog. None are
/// returned if it's closed without picking.
#[tauri::command]
async fn pick(
    app: AppHandle,
    title: String,
    extensions: Vec<String>,
    several: bool,
) -> Result<Vec<PathBuf>, String> {
    let (picked, picking) = std::sync::mpsc::channel();
    let scope = app.asset_protocol_scope();
    app.run_on_main_thread(move || {
        let dialog = rfd::AsyncFileDialog::new().set_title(title);
        let (folder, file, files);
        if extensions.is_empty() {
            (folder, file, files) = (Some(dialog.pick_folder()), None, None);
        } else {
            let dialog = dialog.add_filter("Files", &extensions);
            if several {
                (folder, file, files) = (None, None, Some(dialog.pick_files()));
            } else {
                (folder, file, files) = (None, Some(dialog.pick_file()), None);
            }
        }
        tauri::async_runtime::spawn(async move {
            let mut found = Vec::new();
            if let Some(folder) = folder {
                found.extend(folder.await);
            }
            if let Some(file) = file {
                found.extend(file.await);
            }
            if let Some(files) = files {
                found.extend(files.await.unwrap_or_default());
            }
            let found: Vec<PathBuf> = found.iter().map(|f| f.path().to_path_buf()).collect();
            for path in &found {
                // To be played, as what's dropped on the window can be.
                let _ = if path.is_dir() {
                    scope.allow_directory(path, true)
                } else {
                    scope.allow_file(path)
                };
            }
            let _ = picked.send(found);
        });
    })
    .map_err(|e| e.to_string())?;
    tauri::async_runtime::spawn_blocking(move || picking.recv().unwrap_or_default())
        .await
        .map_err(|e| e.to_string())
}

fn open(what: impl AsRef<OsStr>) -> Result<(), String> {
    Command::new("open")
        .arg(what)
        .spawn()
        .map(|_| ())
        .map_err(|e| e.to_string())
}

/// Opens the page the latest version is downloaded from, in the browser.
#[tauri::command]
fn open_release() -> Result<(), String> {
    open(RELEASE)
}

/// Opens the licenses of what the app includes (packaging/licenses.py), to read them.
#[tauri::command]
fn open_licenses(app: AppHandle) -> Result<(), String> {
    let resources = app.path().resource_dir().map_err(|e| e.to_string())?;
    open(resources.join("licenses.txt"))
}

fn tell(stdin: &mut ChildStdin, asked: &Value) -> Result<(), String> {
    writeln!(stdin, "{asked}").map_err(|e| e.to_string())
}

fn main() {
    tauri::Builder::default()
        .manage(Engine::default())
        .manage(Installing::default())
        .manage(Working::default())
        .invoke_handler(tauri::generate_handler![
            start,
            restart,
            install,
            send,
            pick,
            open_release,
            open_licenses
        ])
        .build(tauri::generate_context!())
        .expect("Zong couldn't open its window")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                if let Some(mut uv) = app.state::<Working>().0.lock().unwrap().take() {
                    let _ = uv.kill();
                }
            }
        });
}
