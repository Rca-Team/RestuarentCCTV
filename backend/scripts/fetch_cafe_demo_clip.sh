#!/usr/bin/env bash
# Licensed high-corner restaurant clip for the sales demo.
# Mixkit Stock Video Free License. The file is not committed.
# See samples/README.md for source and license notes.
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p samples
dest=samples/mixkit_restaurant_roof.mp4
if [[ -f "$dest" ]]; then
  echo "already present: $dest"
  exit 0
fi
url="https://assets.mixkit.co/videos/4385/4385-1080.mp4"
echo "downloading $url"
curl -L --fail --retry 3 -o "$dest" "$url"
echo "saved $dest"
