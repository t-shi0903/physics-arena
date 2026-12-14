#!/usr/bin/env bash
# Second channel "Physics Lab 3D" (owner 2026-12-14): the same code runs from a copy inside channels/lab/, so every
# data folder the pipeline uses (queue, videos, results, thumbs...) is that channel's own and nothing of the 2D
# channel is touched. The copied code folders are git-ignored (channels/lab/.gitignore); only data is committed.
set -e
cd "$(dirname "$0")/.."
mkdir -p channels/lab
for d in pipeline sims scripts tests; do rm -rf "channels/lab/$d"; cp -r "$d" "channels/lab/$d"; done
for f in requirements.txt; do [ -f "$f" ] && cp "$f" channels/lab/ || true; done
echo "channels/lab ready"
