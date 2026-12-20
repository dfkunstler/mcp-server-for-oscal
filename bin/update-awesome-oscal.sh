#!/bin/bash

#==============================================================================
# awesome-oscal update script
#==============================================================================
# Downloads the awesome-oscal list from GitHub and records the commit it came from (#64).
# https://github.com/oscal-club/awesome-oscal
#
# Usage: hatch run update-awesome-oscal (or ./bin/update-awesome-oscal.sh)
#
# The script will:
#   1. Resolve the main branch to a commit SHA
#   2. Download README.md at that commit to data/oscal_docs/awesome-oscal.md
#   3. Record the commit in data/oscal_docs/awesome-oscal.SOURCE_COMMIT
#
# The file is fetched at the resolved commit, not at main, so the recorded commit is the
# commit of the bundled file even when main moves during the run.
#==============================================================================

SCRIPT_DIR="$(CDPATH="" cd -- "$(dirname -- "$0")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
DEST_DIR="$PROJECT_ROOT/data/oscal_docs"
REPOSITORY_URL="https://github.com/oscal-club/awesome-oscal"

SOURCE_COMMIT=$(git ls-remote "$REPOSITORY_URL" refs/heads/main | cut -f1)
if ! [[ "$SOURCE_COMMIT" =~ ^[0-9a-f]{40}$ ]]; then
    echo "FAIL 5: cannot resolve main to a commit SHA: '$SOURCE_COMMIT'" >&2
    exit 5
fi
echo "Source commit: $SOURCE_COMMIT"

TMP_FILE="$DEST_DIR/awesome-oscal.md.download"
curl -fsSL -o "$TMP_FILE" \
    "https://raw.githubusercontent.com/oscal-club/awesome-oscal/$SOURCE_COMMIT/README.md" \
    || { rm -f "$TMP_FILE"; echo "FAIL 4: download failed" >&2; exit 4; }
mv -f "$TMP_FILE" "$DEST_DIR/awesome-oscal.md" || { echo "FAIL 3"; exit 3; }
printf '%s\n' "$SOURCE_COMMIT" > "$DEST_DIR/awesome-oscal.SOURCE_COMMIT" || { echo "FAIL 6"; exit 6; }

echo "SUCCESS!"
