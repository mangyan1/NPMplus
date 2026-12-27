#!/usr/bin/env bash
set -euo pipefail

# Fetch a URL with retries. raw.githubusercontent.com intermittently answers with
# 5xx responses (and occasionally error bodies behind a 200), which must not fail
# the whole dependency-updates run on a single blip.
# Usage: fetch-retry.sh <url> <output-file>

url="$1"
out="$2"
max_attempts=5

for attempt in $(seq 1 "$max_attempts"); do
    if curl -sSfL --retry 2 --max-time 60 "$url" -o "$out"; then
        exit 0
    fi
    if [ "$attempt" -eq "$max_attempts" ]; then
        echo "::error fetch failed after $attempt attempts: $url" >&2
        exit 1
    fi
    sleep $((attempt * 5))
done
