#!/bin/bash
# Builds fixtures/lock.elf from lock.c and tables.h. Needs clang and lld (any recent version); run it after
# ../blueprint.py, which writes tables.h. The result is the same bytes on every machine with the same clang.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
out="$here/../../fixtures/lock.elf"
clang --target=mips-linux-gnu -mips32r2 -msoft-float -O2 -ffreestanding -fno-builtin -fno-pic -mno-abicalls -G0 \
      -fno-asynchronous-unwind-tables -fno-ident -nostdlib -static -fuse-ld=lld \
      -Wl,-e,__start -Wl,--build-id=none -Wl,-s -Wl,--image-base=0x400000 -o "$out" "$here/lock.c"
chmod 644 "$out"
