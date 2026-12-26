#!/bin/sh
# Releases Zong from this Mac: sh packaging/release.sh 0.25.0
# It builds the app and runs what needs a Mac: the tests, the linters, the type checks. If all is well, it pushes the version's
# commit and its tag, with the app in a draft release. GitHub then checks the rest, on Linux, before it publishes that draft and
# the formula (.github/workflows/release.yml).
set -eu
version=${1:?"Which version? sh packaging/release.sh 0.25.0"}
tag=v$version
cd "$(dirname "$0")/.."

say() { printf '\n\033[1m%s\033[0m\n' "$1"; }
no() { echo "$1" >&2; exit 1; }

echo "$version" | grep -qE '^[0-9]+\.[0-9]+\.[0-9]+$' || no "“${version}” isn't a version, like 0.25.0."
[ "$(uname -sm)" = "Darwin arm64" ] || no "The app is built on an Apple Silicon Mac."
[ "$(git branch --show-current)" = main ] || no "Releases are made from main."
[ -z "$(git status --porcelain)" ] || no "There are changes that aren't committed."
git fetch -q origin main
git merge-base --is-ancestor origin/main HEAD || no "GitHub's main has commits this one doesn't: pull them first."
[ -z "$(git ls-remote origin "refs/tags/$tag")" ] && ! git rev-parse -q --verify "refs/tags/$tag" >/dev/null || no "$tag exists already."
gh auth status >/dev/null 2>&1 || no "Log in to GitHub first: gh auth login"

logs=$(mktemp -d)
committed=
finish() { [ -n "$committed" ] || git checkout -q -- pyproject.toml uv.lock; rm -rf "$logs"; }
trap finish EXIT
sed -i '' "s/^version = \".*\"/version = \"$version\"/" pyproject.toml
uv lock -q

say "Building the app…"
export RUSTFLAGS="--remap-path-prefix=$HOME=~"  # what's compiled says where it was: not whose Mac it was on
rm -rf desktop/src-tauri/target/release/bundle
(cd desktop && CI=true npx --yes @tauri-apps/cli@2 build --config "{\"version\": \"$version\"}") >"$logs/build" 2>&1 || { tail -30 "$logs/build"; exit 1; }
app=desktop/src-tauri/target/release/bundle/macos/Zong.app
dmg=desktop/src-tauri/target/release/bundle/dmg/Zong_${version}_aarch64.dmg
[ -f "$dmg" ] || no "There's no $dmg."
codesign --verify --deep --strict "$app"
if grep -rlaF "$HOME" "$app"; then no "These say where they were built: the app isn't released."; fi

say "Testing…"
uv sync -q --frozen  # first, as the core is built with it: the checks all use it
uv run -q --frozen pytest -q -n 4 >"$logs/tests" 2>&1 & tests=$!
{ uv run -q --frozen ruff check src tests && uv run -q --frozen pyright; } >"$logs/lint" 2>&1 & lint=$!
cargo clippy -q --release --manifest-path desktop/src-tauri/Cargo.toml -- -D warnings >"$logs/clippy" 2>&1 & clippy=$!
failed=
wait $tests || failed="$failed tests"
wait $lint || failed="$failed lint"
wait $clippy || failed="$failed clippy"
tail -1 "$logs/tests"
for one in $failed; do say "$one:"; tail -40 "$logs/$one"; done
[ -z "$failed" ] || no "Not released."

say "Sending it to GitHub…"
git commit -q -m "Release $tag" pyproject.toml uv.lock
committed=yes
git push -q origin main
gh release create "$tag" --draft --title "$tag" --generate-notes --target "$(git rev-parse HEAD)" "$dmg"
git tag "$tag"
git push -q origin "$tag"
say "$tag is published once its checks pass: gh run watch"
