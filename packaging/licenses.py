"""Writes the licenses of what each app includes: to be run again when their libraries change.

    python3 packaging/licenses.py

The Rust libraries' come with them. The others' are in packaging/licenses/, for what INCLUDED says is in each app.
"""
import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).parent.parent
TEXTS = Path(__file__).parent / "licenses"
CARGO = Path.home() / ".cargo/bin/cargo"
LICENSE = re.compile(r"^(licen[sc]e|copying|copyright|notice|unlicense)", re.IGNORECASE)

# The Rust crate each app is built on, for what, and where its licenses go.
APPS = {
    "Mac": ("desktop/src-tauri", "aarch64-apple-darwin", "desktop/src-tauri/licenses.txt"),
    "Android": ("core", "aarch64-linux-android", "android/app/src/main/assets/licenses.txt"),
}
# What isn't a Rust library: its name, and its license in TEXTS.
INCLUDED = {
    "Mac": [("uv", "uv")],
    "Android": [
        ("youtubedl-android", "GPL-3.0"), ("GNU Readline", "GPL-3.0"), ("GNU dbm", "GPL-3.0"),
        ("AndroidX", "Apache-2.0"), ("Kotlin, kotlinx.coroutines and kotlinx.serialization", "Apache-2.0"),
        ("ZXing", "Apache-2.0"), ("Java Native Access", "Apache-2.0"), ("Guava", "Apache-2.0"), ("Jackson", "Apache-2.0"),
        ("Apache Commons IO and Compress", "Apache-2.0"), ("Dagger", "Apache-2.0"), ("OpenSSL", "Apache-2.0"),
        ("libandroid-support", "Apache-2.0"), ("wcwidth", "wcwidth"), ("Checker Framework qualifiers", "checker-qual"),
        ("ONNX Runtime", "onnxruntime"), ("ONNX Runtime's own libraries", "onnxruntime-others"), ("whisper.cpp", "whisper.cpp"),
        ("yt-dlp", "yt-dlp"), ("Python", "Python"), ("QuickJS", "QuickJS"), ("ncurses", "ncurses"), ("libffi", "libffi"),
        ("zlib", "zlib"), ("Expat", "expat"), ("bzip2", "bzip2"), ("liblzma", "liblzma"),
    ],
}
ABOUT = {
    "Mac": "Zong is under the MIT license. It includes these, under their own:",
    "Android": "Zong's own code is under the MIT license. This app includes youtubedl-android, which is under the GNU General "
               "Public License, version 3: so is the app as a whole. Its source code is at "
               "https://github.com/lafarguem/zong. It includes these, under their own licenses:",
}


def crates(folder: str, target: str) -> list[dict]:
    """The crates built into the one in `folder`, as `cargo metadata` tells them."""
    def cargo(*asked: str) -> str:
        return subprocess.run([CARGO, *asked], cwd=ROOT / folder, check=True, capture_output=True, text=True).stdout

    built = {tuple(line.split()[:2]) for line in cargo("tree", "--edges", "normal,no-proc-macro", "--prefix", "none", "--target", target).splitlines() if line}
    every = json.loads(cargo("metadata", "--format-version", "1", "--filter-platform", target))["packages"]
    return [crate for crate in every if crate["source"] and (crate["name"], f"v{crate['version']}") in built]


def of_crate(crate: dict) -> list[str]:
    """Its license's texts: only MIT's, if it can be had under it."""
    files = sorted(file for file in Path(crate["manifest_path"]).parent.iterdir() if file.is_file() and LICENSE.match(file.name))
    if "MIT" in crate["license"] and " AND " not in crate["license"]:
        files = [file for file in files if "mit" in file.name.lower()] or files
    if files:
        return [file.read_text(errors="replace") for file in files]
    if "MIT" in crate["license"]:
        whose = f"Copyright (c) {', '.join(crate['authors']) or crate['repository']}"
        return [(TEXTS / "MIT.txt").read_text().replace("Copyright (c) <year> <copyright holders>", whose)]
    return [(TEXTS / f"{crate['license']}.txt").read_text()]


def main() -> None:
    for app, (folder, target, written) in APPS.items():
        under = defaultdict(list)  # a text -> what's under it
        for name, text in INCLUDED[app]:
            under[(TEXTS / f"{text}.txt").read_text().strip()].append(name)
        under[(TEXTS / "Rust.txt").read_text().strip()].append("Rust's standard library")
        for crate in crates(folder, target):
            for text in of_crate(crate):
                under[text.strip()].append(crate["name"])
        path = ROOT / written
        path.parent.mkdir(exist_ok=True)
        path.write_text(ABOUT[app] + "\n\n" + "\n\n\n".join(f"== {', '.join(dict.fromkeys(names))}\n\n{text}" for text, names in under.items()) + "\n")
        print(f"{written}: {sum(map(len, under.values()))} under {len(under)} texts, {path.stat().st_size // 1000} KB")


if __name__ == "__main__":
    main()
