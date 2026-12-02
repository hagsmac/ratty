#!/bin/bash
# Open Ratty and play an X3D scene rendered by x3d.wgpu (our engine), then leave a normal shell.
#   ./run_x3dshot.sh scene.x3d                      a still
#   ./run_x3dshot.sh scene.x3d --frames 24 --span 6 an animated loop (Enter stops it)
# Needs x3d-view on PATH (or X3D_VIEW=...) and ratty on PATH (or RATTY=...).
set -euo pipefail
[ $# -ge 1 ] || { sed -n '2,5p' "$0"; exit 1; }
SCENE="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"   # absolute, before we cd
shift
set -- "$SCENE" "$@"
cd "$(dirname "$0")"
RATTY=${RATTY:-ratty}
CONFIG="${TMPDIR:-/tmp}/ratty-gobbler.toml"   # the glowing gobbler cursor, if the gobbler folder is present
if [ -f ../gobbler/ratty-gobbler.toml.in ]; then
  sed "s|@GOBBLER_DIR@|$(cd ../gobbler && pwd)|g" ../gobbler/ratty-gobbler.toml.in > "$CONFIG"
  CFG=(-c "$CONFIG")
else
  CFG=()
fi
ARGS=$(printf '%q ' "$@")
exec "$RATTY" ${CFG[@]+"${CFG[@]}"} -T "x3dshot: $(basename "$1")" \
  -e /bin/zsh -c "python3 x3dshot.py $ARGS; exec /bin/zsh -i"
