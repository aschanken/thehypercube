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
rg_version=16.0.0
rg_url="${PI_KIT_RG_URL:-https://github.com/BurntSushi/ripgrep/releases/download/$rg_version/ripgrep-$rg_version-x86_64-unknown-linux-musl.tar.gz}"
rg_sha256="${PI_KIT_RG_SHA256:-54268ab4643c00a290a29b0086066d64b3f56236dd805ec64629a86f9bd29fd0}"
fd_version=v10.5.2
fd_url="${PI_KIT_FD_URL:-https://github.com/sharkdp/fd/releases/download/$fd_version/fd-$fd_version-x86_64-unknown-linux-musl.tar.gz}"
fd_sha256="${PI_KIT_FD_SHA256:-7e2d07fa2b8807642aaec67b7e2972a9fbe4db26fcb340a7372392db42b26694}"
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
mkdir -p "$stage/node/bin" "$stage/node/extra-lib" "$stage/pi"
tar -xJf "$stage/node.tar.xz" -C "$stage/node" --strip-components=1
cp -L "$libatomic" "$stage/node/extra-lib/libatomic.so.1"
fetch_bin() {
  local name="$1" bin_url="$2" bin_sha="$3" ver="$4"
  echo "pi kit: fetching $name $ver"
  curl -fsSL "$bin_url" -o "$stage/$name.tar.gz" || die "could not download $bin_url"
  echo "$bin_sha  $stage/$name.tar.gz" | sha256sum --check --status || die "the $name archive's checksum is not the expected one"
  mkdir -p "$stage/$name-extract"
  tar -xzf "$stage/$name.tar.gz" -C "$stage/$name-extract"
  local found
  found="$(find "$stage/$name-extract" -type f -name "$name" | awk 'NR == 1 { print }')"
  [ -n "$found" ] && [ -f "$found" ] || die "the $name archive holds no $name binary"
  cp "$found" "$stage/node/bin/$name"
  chmod 0755 "$stage/node/bin/$name"
  [ -x "$stage/node/bin/$name" ] || die "$name binary is not executable"
}
fetch_bin rg "$rg_url" "$rg_sha256" "$rg_version"
fetch_bin fd "$fd_url" "$fd_sha256" "$fd_version"
cp "$here/runtime/package.json" "$here/runtime/package-lock.json" "$stage/pi/"
echo "pi kit: installing pi from the npm registry"
(cd "$stage/pi" && PATH="$stage/node/bin:$PATH" LD_LIBRARY_PATH="$stage/node/extra-lib" \
  npm ci --ignore-scripts --omit=dev --no-audit --no-fund)
agent=node_modules/@earendil-works/pi-coding-agent
[ -f "$stage/pi/$agent/dist/bundle/cli.js" ] || die "the install holds no $agent/dist/bundle/cli.js"
pi_version="$(sed -n 's/.*"@earendil-works\/pi-coding-agent": "\([^"]*\)".*/\1/p' "$here/runtime/package.json" | head -n 1)"

mkdir -p "$src"
mv "$stage/node" "$stage/pi" "$src/"
echo "pi $pi_version, node v$node_version, rg $rg_version, fd $fd_version, fetched $(date -Iseconds)" > "$src/VERSION"
echo "pi kit: runtime ready in $src; now run $here/build.sh"
