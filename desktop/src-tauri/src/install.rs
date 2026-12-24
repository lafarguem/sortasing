//! What the app installs the first time, and again when an update needs other packages: Python and Sortasing's
//! packages, with the uv it ships and exactly as uv.lock says, and ffmpeg. All in its own folder: it leaves your
//! other Pythons alone. Sortasing's own code isn't installed: it runs from the app.

use std::collections::VecDeque;
use std::fs;
use std::io::{BufRead, BufReader};
use std::os::unix::fs::symlink;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;

use tauri::{AppHandle, Manager};

const PYTHON_VERSION: &str = "3.14";

/// The uv at work, to be stopped with the app.
#[derive(Default)]
pub struct Working(pub Mutex<Option<Child>>);

pub struct Installation {
    /// Sortasing's code, with uv.lock and programs.txt, in the app.
    code: PathBuf,
    /// Everything installed.
    data: PathBuf,
    uv: PathBuf,
}

impl Installation {
    pub fn of(app: &AppHandle) -> Result<Self, String> {
        let paths = app.path();
        let resources = paths.resource_dir().map_err(|e| e.to_string())?;
        let program = std::env::current_exe().map_err(|e| e.to_string())?;
        Ok(Self {
            code: resources.join("python"),
            data: paths.app_data_dir().map_err(|e| e.to_string())?,
            uv: program.with_file_name("uv"),
        })
    }

    fn done(&self) -> PathBuf {
        self.data.join("installed")
    }

    /// What has to be installed: once done, it's written down, to be compared with what an update needs.
    fn wanted(&self) -> Result<String, String> {
        let read =
            |name| fs::read_to_string(self.code.join(name)).map_err(|e| format!("{name}: {e}"));
        Ok(format!(
            "{PYTHON_VERSION}\n{}\n{}",
            read("uv.lock")?,
            read("programs.txt")?
        ))
    }

    pub fn is_current(&self) -> Result<bool, String> {
        let wanted = self.wanted()?;
        Ok(fs::read_to_string(self.done()).is_ok_and(|done| done == wanted))
    }

    /// Whether nothing was ever installed: not just out of date.
    pub fn is_first(&self) -> bool {
        !self.done().exists()
    }

    /// Runs Python on the app's own code, finding the programs installed.
    pub fn python(&self) -> Command {
        let mut python = Command::new(self.data.join("env/bin/python"));
        let path = std::env::var("PATH").unwrap_or_default();
        python
            .env("PATH", format!("{}:{path}", self.programs().display()))
            .env("PYTHONPATH", &self.code)
            // Python keeps what it compiles beside the code, and the app mustn't change: its signature would break.
            .env("PYTHONPYCACHEPREFIX", self.data.join("compiled"))
            .env_remove("PYTHONHOME");
        python
    }

    fn programs(&self) -> PathBuf {
        self.data.join("programs")
    }

    /// Installs it all; `say` is told what's going on. Stopped halfway, it goes on from there the next time.
    pub fn install(&self, working: &Working, say: impl Fn(&str)) -> Result<(), String> {
        let wanted = self.wanted()?;
        fs::create_dir_all(&self.data).map_err(|e| e.to_string())?;
        say("Installing Python…");
        let project = self.code.as_os_str();
        self.uv(working, &say, |uv| {
            uv.args(["sync", "--frozen", "--no-dev", "--no-install-project"])
                .arg("--project")
                .arg(project);
        })?;
        say("Installing ffmpeg…");
        let packages = self.data.join("ffmpeg");
        self.uv(working, &say, |uv| {
            uv.args([
                "pip",
                "install",
                "--require-hashes",
                "--no-deps",
                "--python",
            ])
            .arg(self.data.join("env/bin/python"))
            .arg("--target")
            .arg(&packages)
            .arg("-r")
            .arg(self.code.join("programs.txt"));
        })?;
        self.link_ffmpeg(&packages)
            .map_err(|e| format!("ffmpeg: {e}"))?;
        fs::write(self.done(), wanted).map_err(|e| e.to_string())?;
        let _ = fs::remove_dir_all(self.data.join("cache")); // what was downloaded is installed
        Ok(())
    }

    fn link_ffmpeg(&self, packages: &Path) -> std::io::Result<()> {
        let program = fs::read_dir(packages.join("imageio_ffmpeg/binaries"))?
            .filter_map(Result::ok)
            .map(|entry| entry.path())
            .find(|path| {
                path.file_name()
                    .is_some_and(|name| name.to_string_lossy().starts_with("ffmpeg-"))
            })
            .ok_or_else(|| std::io::Error::other("it isn't in its package"))?;
        fs::create_dir_all(self.programs())?;
        let link = self.programs().join("ffmpeg");
        let _ = fs::remove_file(&link);
        symlink(program, link)
    }

    fn uv(
        &self,
        working: &Working,
        say: impl Fn(&str),
        asked: impl FnOnce(&mut Command),
    ) -> Result<(), String> {
        let mut uv = Command::new(&self.uv);
        asked(&mut uv);
        let mut child = uv
            .env("UV_PROJECT_ENVIRONMENT", self.data.join("env"))
            .env("UV_PYTHON_INSTALL_DIR", self.data.join("python"))
            .env("UV_CACHE_DIR", self.data.join("cache"))
            .env("UV_PYTHON", PYTHON_VERSION)
            .env("UV_PYTHON_PREFERENCE", "only-managed")
            .env("UV_NO_CONFIG", "1")
            .env("NO_COLOR", "1")
            .env_remove("VIRTUAL_ENV")
            .current_dir(&self.data)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::piped())
            .spawn()
            .map_err(|e| format!("uv: {e}"))?;
        let stderr = child.stderr.take().unwrap();
        *working.0.lock().unwrap() = Some(child);
        let mut last = VecDeque::new();
        for line in BufReader::new(stderr).lines().map_while(Result::ok) {
            eprintln!("{line}");
            let line = line.trim();
            if line.starts_with("Downloading ") {
                say(&format!("{line}…"));
            }
            if last.len() == 6 {
                last.pop_front();
            }
            last.push_back(line.to_owned());
        }
        let mut child = working.0.lock().unwrap().take().ok_or("stopped")?;
        if child.wait().map_err(|e| e.to_string())?.success() {
            Ok(())
        } else {
            Err(Vec::from(last).join("\n"))
        }
    }
}
