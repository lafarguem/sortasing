"""Builds the core for this Mac, and puts it with the Python that calls it in src/zong: zong_core.py, and the library it loads.

Run when Zong is installed (hatch_build.py: `uv sync` and `uv run` do it again once the core has changed), and before the
desktop app is built, which ships both. Needs Rust: https://rustup.rs, or `brew install rust`."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parent
ZONG = CORE.parent / "src" / "zong"
LIBRARY = CORE / "target" / "release" / "libzong_core.dylib"


def at_once(bindings: Path) -> None:
    """UniFFI's Python hands everything to Rust a byte at a time, which takes seconds for a take's sound: this copies it whole."""
    code = bindings.read_text()
    copy = "ctypes.memmove(ctypes.addressof(self.rbuf.data.contents) + self.rbuf.len, {}, {})\n"
    for slow, given in (("struct.pack(format, value)", copy.format("struct.pack(format, value)", "size")),
                        ("value", copy.format("bytes(value)", "len(value)"))):
        loop = f"for i, byte in enumerate({slow}):\n                self.rbuf.data[self.rbuf.len + i] = byte\n"
        if code.count(loop) != 1:
            sys.exit("UniFFI writes its Python another way now: see at_once() in core/python.py.")
        code = code.replace(loop, given)
    bindings.write_text(code)


def build() -> None:
    cargo = shutil.which("cargo") or shutil.which("cargo", path=Path.home() / ".cargo" / "bin")
    if cargo is None:
        sys.exit("Zong's core is in Rust, which isn't installed: get it at https://rustup.rs, or with `brew install rust`.")
    env = {**os.environ, "MACOSX_DEPLOYMENT_TARGET": "13.0"}
    for asked in (["build", "--release", "--locked", "--lib"],
                  ["run", "--release", "--locked", "--quiet", "--bin", "uniffi-bindgen", "generate", "--library", str(LIBRARY),
                   "--language", "python", "--no-format", "--out-dir", str(ZONG)]):
        subprocess.run([cargo, *asked], cwd=CORE, env=env, check=True)
    at_once(ZONG / "zong_core.py")
    new = ZONG / f".{LIBRARY.name}"
    shutil.copy(LIBRARY, new)
    new.replace(ZONG / LIBRARY.name)  # not written over: a Zong that's running has it open


if __name__ == "__main__":
    build()
