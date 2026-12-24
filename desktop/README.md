# Woodshed's desktop app

A [Tauri](https://tauri.app) window over Woodshed's Python side: `ui/` is the page, `src-tauri/` the Rust that opens
it and starts `python -m woodshed.desktop`, whose docstring lists what the two tell each other.

For now it runs on this checkout's own `.venv` (`uv sync`) and Homebrew's ffmpeg, with the settings, library and
models `shed init` set up. `WOODSHED_PYTHON` picks another Python. It needs Rust and Node:

```sh
cd desktop
npx @tauri-apps/cli@2 dev     # run it (the microphone is then your terminal's to allow)
npx @tauri-apps/cli@2 build   # make src-tauri/target/release/bundle/macos/Woodshed.app
```
