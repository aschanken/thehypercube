#!/bin/bash
# Build the pi kit image, hypercube/kit-<name>:latest (default name: pi), from this folder's launcher and the
# runtime in PI_KIT_SRC (node/ and pi/, too large to keep in the repo: see README.md). The source is only read.
#   kits/pi/build.sh [name]
set -euo pipefail
here="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
src="${PI_KIT_SRC:-$HOME/.cache/hypercube/kit-src/pi}"
for need in node/bin/node pi/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js; do
  [ -e "$src/$need" ] || { echo "pi kit: $src/$need is missing (run $here/fetch.sh, or set PI_KIT_SRC)" >&2; exit 2; }
done
stage="$(mktemp -d "${TMPDIR:-/tmp}/hc-kit-pi.XXXXXX")"
trap 'rm -rf "$stage"' EXIT
cp -a "$src/node" "$src/pi" "$stage/"
[ ! -f "$src/VERSION" ] || cp -a "$src/VERSION" "$stage/"
cp -a "$here/bin" "$here/lib" "$stage/"
"${HYPERCUBE:-hypercube}" kit dir "$stage" --name "${1:-pi}"
