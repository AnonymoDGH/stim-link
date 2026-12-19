#!/bin/sh
# Builds nuld-av (libnuldav.a + netring.irx) and link (link.elf) with the ps2dev toolchain.
# Needs PS2DEV, PS2SDK and GSKIT set (or the toolchain in PATH with its usual /usr/local/ps2dev layout).
set -e
cd "$(dirname "$0")"
export PS2DEV="${PS2DEV:-/usr/local/ps2dev}"
export PS2SDK="${PS2SDK:-$PS2DEV/ps2sdk}"
export GSKIT="${GSKIT:-$PS2DEV/gsKit}"
export PATH="$PATH:$PS2DEV/bin:$PS2DEV/ee/bin:$PS2DEV/iop/bin:$PS2DEV/dvp/bin:$PS2SDK/bin"
(cd nuld-av && make)
(cd link && make)
mkdir -p dist
cp link/link.elf dist/link.elf
echo "Stim Link: dist/link.elf built"
