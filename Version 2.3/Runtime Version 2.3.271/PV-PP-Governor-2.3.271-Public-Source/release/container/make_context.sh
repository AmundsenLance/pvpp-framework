#!/usr/bin/env bash
# Author-side: assemble ctx/ (the Docker build context) from the repository tree. Not needed on the Mac if you were given a kit with ctx/ already in it.
# usage: make_context.sh REPO_ROOT     (writes REPO_ROOT/release/container/ctx; builds the wheel with `pip wheel --no-deps`, exports the public tree)
set -eu
R="$(cd "$1" && pwd)"; here="$R/release/container"
rm -rf "$here/ctx"; mkdir -p "$here/ctx/dist"
tmp="$(mktemp -d)"; cp -r "$R" "$tmp/src"; find "$tmp/src" -name __pycache__ -type d -prune -exec rm -rf {} +; rm -rf "$tmp/src/parents" "$tmp/src/qualification_metadata" "$tmp/src/release/container/ctx"
python3 -m pip wheel --no-deps -q -w "$here/ctx/dist" "$tmp/src"
cp "$R/release/requirements-beta.txt" "$here/ctx/requirements-beta.txt"
python3 "$R/release/tools/make_public_tree.py" --src "$R" --dest "$here/ctx/tree" >/dev/null
rm -rf "$tmp"
( cd "$here/ctx" && find . -type f ! -name MANIFEST.sha256 | sed 's|^\./||' | LC_ALL=C sort | while read -r f; do printf '%s  %s\n' "$(sha256sum "$f" | cut -d' ' -f1)" "$f"; done ) > "$here/ctx/MANIFEST.sha256"
echo "ctx: $(wc -l < "$here/ctx/MANIFEST.sha256") files"
