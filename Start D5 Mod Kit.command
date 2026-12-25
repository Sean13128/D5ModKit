#!/bin/zsh
set -eu
kit_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
cd -- "$kit_dir"
if [[ ! -x "$kit_dir/.venv-macos/bin/python" ]]; then
  print "Set up the Mac environment first; see docs/MACOS.md."
  exit 1
fi
# freed large buffers go back to the system at once (an install otherwise looks several GB bigger than it is; INSTALLMEM1)
export MallocLargeCache="${MallocLargeCache:-0}"
exec "$kit_dir/.venv-macos/bin/python" "$kit_dir/D5ModKit.pyw" >> "$kit_dir/macos-launch.log" 2>&1
