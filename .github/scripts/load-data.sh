#!/usr/bin/env bash
# Copy the generated data files from the `data` branch into the working tree.
# The data branch holds one commit with no history, so this stays a small fetch.
#
# Usage: .github/scripts/load-data.sh
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

git fetch --no-tags --depth=1 origin data
git -c core.autocrlf=false archive FETCH_HEAD | tar -x
echo "Loaded data branch $(git rev-parse --short FETCH_HEAD):"
git ls-tree -r --format='  %(objectsize:padded) %(path)' FETCH_HEAD
