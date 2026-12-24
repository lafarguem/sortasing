# Sortasing's desktop app

A [Tauri](https://tauri.app) window over Sortasing's Python side: `ui/` is the page, `src-tauri/` the Rust that opens
it and starts `python -m sortasing.desktop`, whose docstring lists what the two tell each other.

The app built installs what it needs when it's first opened (`src-tauri/src/install.rs`): Python and the packages in
`uv.lock`, with the uv it ships (`get-uv.sh`), and ffmpeg (`programs.txt`). `dev` runs on this checkout's own `.venv`
(`uv sync`) and the ffmpeg on your PATH instead. `SORTASING_PYTHON` picks another Python in both. Building needs Rust
and Node:

```sh
cd desktop
npx @tauri-apps/cli@2 dev     # run it (the microphone is then your terminal's to allow)
npx @tauri-apps/cli@2 build   # make Sortasing.app, and its .dmg, in src-tauri/target/release/bundle/
```
