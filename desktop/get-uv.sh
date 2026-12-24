#!/bin/sh
# Gets the uv that's shipped in the app, where Tauri looks for it. Run by its builds.
set -eu
version=0.14.0
sha256=9f29a3f22aff771cb5695eb5e3f77e359177e6d09ea0278b0aa3928ec6b63fb1
cd "$(dirname "$0")/src-tauri"
uv=binaries/uv-aarch64-apple-darwin
if [ -x "$uv" ] && "$uv" --version | grep -q "^uv $version "; then exit 0; fi
mkdir -p binaries
trap 'rm -rf binaries/download' EXIT
mkdir -p binaries/download
curl -sSfL -o binaries/download/uv.tar.gz \
  "https://github.com/astral-sh/uv/releases/download/$version/uv-aarch64-apple-darwin.tar.gz"
echo "$sha256  binaries/download/uv.tar.gz" | shasum -a 256 -c - >/dev/null
tar -xzf binaries/download/uv.tar.gz -C binaries/download
mv binaries/download/uv-aarch64-apple-darwin/uv "$uv"
