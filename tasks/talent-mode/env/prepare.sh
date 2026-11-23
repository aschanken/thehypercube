#!/bin/bash
# Runs on the host before the image build: exports a pinned snapshot of the Talent repo into the build context.
#   HC_TALENT_SRC  a local clone of Talent (default: clone https://github.com/aschanken/talent into ~/.cache/hypercube)
#   HC_TALENT_REF  the commit to snapshot (default below; the task's graders were written against it)
set -euo pipefail
REF="${HC_TALENT_REF:-6f9e257b87054eacf3489441f23691471d22f3d4}"
SRC="${HC_TALENT_SRC:-$HOME/.cache/hypercube/talent}"
if [ ! -d "$SRC/.git" ]; then
  mkdir -p "$(dirname "$SRC")"
  git clone -q https://github.com/aschanken/talent "$SRC"
fi
if ! git -C "$SRC" cat-file -e "$REF^{commit}" 2>/dev/null; then
  git -C "$SRC" fetch -q --depth=50 origin "$REF" || git -C "$SRC" fetch -q origin
fi
git -C "$SRC" archive --format=tar.gz -o "$PWD/talent.tar.gz" "$REF"
echo "$REF" > talent.ref
