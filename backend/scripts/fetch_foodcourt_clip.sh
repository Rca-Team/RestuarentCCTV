#!/usr/bin/env bash
# Download the Pexels food-court clip used for the real-footage table test.
# License: Pexels License (free to use, including testing). Do not commit the video.
# Source: https://www.pexels.com/video/bustling-indoor-food-court-with-diverse-crowd-34783543/
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT="$ROOT/samples/pexels_foodcourt_a.mp4"
mkdir -p "$ROOT/samples"
if [[ -f "$OUT" ]]; then
  echo "already present: $OUT"
  exit 0
fi
curl -L --fail --retry 3 -A "Mozilla/5.0" -e "https://www.pexels.com/" -o "$OUT" \
  "https://www.pexels.com/download/video/34783543/"
echo "saved $OUT"
