#!/bin/bash
# Put the pi kit's runtime (node/ and pi/) into PI_KIT_SRC, for build.sh. Downloads Node from nodejs.org (checked
# against the checksum below) and pi's packages from the npm registry (checked against runtime/package-lock.json).
#   kits/pi/fetch.sh
set -euo pipefail
here="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
src="${PI_KIT_SRC:-$HOME/.cache/hypercube/kit-src/pi}"
node_version=26.13.1
sha256="${PI_KIT_NODE_SHA256:-5c063e46bab0fbc1c17cc445d7ff129cbdcd0471be6ed83b6ab864f8143bc864}"
url="${PI_KIT_NODE_URL:-https://nodejs.org/dist/v$node_version/node-v$node_version-linux-x64.tar.xz}"
die() { echo "pi kit: $1" >&2; exit "${2:-1}"; }

[ ! -e "$src/node" ] && [ ! -e "$src/pi" ] || die "$src already holds a runtime: remove it, or set PI_KIT_SRC" 2
[ "$(uname -m)" = x86_64 ] || die "only linux x86_64 is packaged; this machine is $(uname -m)"
# Node needs libatomic, which a room's image may not have: the kit carries this machine's.
libatomic="${PI_KIT_LIBATOMIC:-$({ ldconfig -p 2>/dev/null || /sbin/ldconfig -p; } | awk '/libatomic\.so\.1 .*x86-64/ { if (!p) p = $NF } END { print p }')}"
[ -f "$libatomic" ] || die "libatomic.so.1 is not installed (Debian and Ubuntu: apt install libatomic1)"

mkdir -p "$(dirname "$src")"
stage="$(mktemp -d "$(dirname "$src")/.fetch.XXXXXX")"   # beside the target: nothing lands there until all is well
trap 'rm -rf "$stage"' EXIT
echo "pi kit: fetching Node $node_version"
curl -fsSL "$url" -o "$stage/node.tar.xz" || die "could not download $url"
echo "$sha256  $stage/node.tar.xz" | sha256sum --check --status || die "the Node archive's checksum is not the expected one"
mkdir -p "$stage/node/extra-lib" "$stage/pi"
tar -xJf "$stage/node.tar.xz" -C "$stage/node" --strip-components=1
cp -L "$libatomic" "$stage/node/extra-lib/libatomic.so.1"
cp "$here/runtime/package.json" "$here/runtime/package-lock.json" "$stage/pi/"
echo "pi kit: installing pi from the npm registry"
(cd "$stage/pi" && PATH="$stage/node/bin:$PATH" LD_LIBRARY_PATH="$stage/node/extra-lib" \
  npm ci --ignore-scripts --omit=dev --no-audit --no-fund)
agent=node_modules/@earendil-works/pi-coding-agent
[ -f "$stage/pi/$agent/dist/bundle/cli.js" ] || die "the install holds no $agent/dist/bundle/cli.js"
pi_version="$(sed -n 's/.*"@earendil-works\/pi-coding-agent": "\([^"]*\)".*/\1/p' "$here/runtime/package.json" | head -n 1)"

mkdir -p "$src"
mv "$stage/node" "$stage/pi" "$src/"
echo "pi $pi_version, node v$node_version, fetched $(date -Iseconds)" > "$src/VERSION"
echo "pi kit: runtime ready in $src; now run $here/build.sh"
