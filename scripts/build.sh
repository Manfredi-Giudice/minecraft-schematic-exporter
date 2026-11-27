#!/usr/bin/env sh
# Build the installable extension zip into dist/.
# Usage: ./scripts/build.sh   (set BLENDER=/path/to/blender if it is not on PATH)
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BLENDER="${BLENDER:-blender}"
mkdir -p "$ROOT/dist"
"$BLENDER" --factory-startup --command extension validate "$ROOT/minecraft_schematic"
"$BLENDER" --factory-startup --command extension build \
  --source-dir "$ROOT/minecraft_schematic" --output-dir "$ROOT/dist"
