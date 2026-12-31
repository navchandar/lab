#!/usr/bin/env bash
# Save generated data files to the `data` branch as a single commit with no
# parent, replacing the previous one. Files not listed are kept as they are on
# the branch, so workflows that update different files don't overwrite each other.
#
# Usage: .github/scripts/save-data.sh "<commit message>" <file>...
#   Paths are relative to the repository root.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

msg=$1
shift
[ "$#" -gt 0 ] || { echo "::error::No files given"; exit 1; }
for f in "$@"; do
  [ -f "$f" ] || { echo "::error::Missing data file: $f"; exit 1; }
done

index=$(mktemp)
trap 'rm -f "$index"' EXIT

for attempt in 1 2 3 4 5; do
  git fetch --no-tags --depth=1 origin data
  base=$(git rev-parse FETCH_HEAD)

  # Start from the branch's current files, then swap in the updated ones
  rm -f "$index"
  GIT_INDEX_FILE=$index git read-tree "$base"
  for f in "$@"; do
    oid=$(git hash-object -w -- "$f")
    GIT_INDEX_FILE=$index git update-index --add --cacheinfo "100644,$oid,$f"
  done
  tree=$(GIT_INDEX_FILE=$index git write-tree)

  if [ "$tree" = "$(git rev-parse "$base^{tree}")" ]; then
    echo "No data changes to save."
    exit 0
  fi

  commit=$(git commit-tree "$tree" -m "$msg")
  # Only replace the commit we started from; retry if another workflow got there first
  if git push --force-with-lease="refs/heads/data:$base" origin "$commit:refs/heads/data"; then
    echo "Saved data branch $(git rev-parse --short "$commit")"
    exit 0
  fi
  echo "Data branch changed during save (attempt $attempt); retrying..."
  sleep $((attempt * 5))
done

echo "::error::Could not save to the data branch"
exit 1
