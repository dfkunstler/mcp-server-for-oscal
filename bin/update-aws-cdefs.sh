#!/bin/bash

#==============================================================================
# OSCAL Schema Update Script
#==============================================================================
# This script downloads and updates AWS Component Definitions from GitHub.
# https://github.com/awslabs/oscal-content-for-aws-services
#
# Purpose:
#   - Pulls the $CURRENT_RELEASE_VERSION of AWS Component Definitions into the project
#
# Usage: ./bin/update-aws-cdefs.sh
#
# The script will:
#   1. Download specified release package from GitHub
#   2. Extracts it and creates a new zip of the files, unchanged (#64), so each bundled
#      file is byte-identical to the upstream file at the tag
#   3. Records the tag's commit in aws-oscal-content.SOURCE_COMMIT
#==============================================================================

# Determine script directory using POSIX-compliant method
# This ensures the script works regardless of where it's called from
SCRIPT_DIR="$(CDPATH="" cd -- "$(dirname -- "$0")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
CURRENT_RELEASE_VERSION="0.2.0"

# Define the target directory where OSCAL schemas will be stored
# This is where the MCP server will look for schema definitions
DEST_DIR="$PROJECT_ROOT/data/component_definitions"

# Release URL
RELEASE_URL="https://github.com/awslabs/oscal-content-for-aws-services/archive/refs/tags/v$CURRENT_RELEASE_VERSION.zip"
# RELEASE_URL="https://github.com/awslabs/oscal-content-for-aws-services/releases/download/v$CURRENT_RELEASE_VERSION/oscal-content-for-aws-services-$CURRENT_RELEASE_VERSION.zip"

# Determine temporary download directory
# Uses system temp directory (TMPDIR, TMP, TEMP, or defaults to /tmp)
# DOWNLOAD_DIR=${TMPDIR:-${TMP:-${TEMP:-/tmp}}}
DOWNLOAD_DIR=${PROJECT_ROOT}/tmp
mkdir "${DOWNLOAD_DIR}"

# Extract filename from the URL for local storage
RELEASE_FILE_NAME=$(basename "$RELEASE_URL")

# Download the OSCAL release archive
# -L flag follows redirects, -o specifies output file
echo "Downloading release from: $RELEASE_URL"
curl -L -o "$DOWNLOAD_DIR"/"$RELEASE_FILE_NAME" $RELEASE_URL || { echo "FAIL 4"; exit 4; }

# Extract files from the archive and move relevant ones to destination
# unzip: -d specifies destination directory; -o overwrites existing files
echo "Extracting release zip to: $DOWNLOAD_DIR"
unzip -o "${DOWNLOAD_DIR}/${RELEASE_FILE_NAME}" -d "$DOWNLOAD_DIR" || { echo "FAIL 3"; exit 3; }

# Record the upstream commit of the tag (#64). GitHub writes the commit SHA as the zip
# comment. The file has no .md/.json/.zip suffix, so the store does not ingest it. A comment
# that is not exactly 40 lowercase hex characters stops the run.
SOURCE_COMMIT=$(unzip -zq "${DOWNLOAD_DIR}/${RELEASE_FILE_NAME}")
if ! [[ "$SOURCE_COMMIT" =~ ^[0-9a-f]{40}$ ]]; then
    echo "FAIL 5: archive comment is not a commit SHA: '$SOURCE_COMMIT'" >&2
    exit 5
fi
echo "Source commit: $SOURCE_COMMIT"

# The files are not minified (#64): the bundled files stay byte-identical to the upstream
# files at the tag, so a client can compare a SHA-256 with its own copy.
WORK_DIR="${DOWNLOAD_DIR}/oscal-content-for-aws-services-${CURRENT_RELEASE_VERSION}/"

cd "$WORK_DIR" || { echo "FAIL 1"; exit 1; }
ZIP_FILE_TEMP_PATH="${DOWNLOAD_DIR}"/aws-oscal-content-v$CURRENT_RELEASE_VERSION.zip
# Create a new zip containing only the relevant (component definition) files
zip -r "${ZIP_FILE_TEMP_PATH}" . || { echo "FAIL 7: zip failed" >&2; exit 7; }
# Remove existing zip files from dest directory - we don't want multiple versions
rm -f "${DEST_DIR}"/aws-oscal-content*.zip
# Copy new zip to destination dir, overwriting existing files
cp -f "${ZIP_FILE_TEMP_PATH}" "${DEST_DIR}" || { echo "FAIL 8"; exit 8; }
printf '%s\n' "$SOURCE_COMMIT" > "${DEST_DIR}/aws-oscal-content.SOURCE_COMMIT" || { echo "FAIL 6"; exit 6; }

# Clean up: remove the downloaded archive file
echo "Cleaning up temporary files..."
rm -rf "${DOWNLOAD_DIR}"

echo "SUCCESS!"
