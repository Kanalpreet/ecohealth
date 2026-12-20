#!/usr/bin/env bash
# Render build command (run from the repository root): bash scripts/render_build.sh
#
# 1. Installs the backend dependencies.
# 2. Rebuilds the health knowledge index (ChromaDB) and downloads the embedding model into
#    backend/.knowledge/ from the knowledge cards in git. Both folders are gitignored, and on
#    Render's free tier anything the RUNNING service writes to disk is lost on restart, so they
#    are produced here, at build time: files created by the build ship with every instance of
#    this deploy (also after a restart). --force = always a fresh index, never a stale one.
#
# The build fails (and Render keeps the previous deploy) if a card is invalid or the model
# can't be downloaded. Needs no database and no API keys.
set -euo pipefail

cd "$(dirname "$0")/.."
python --version
pip install --upgrade pip
pip install -r backend/requirements.txt
python scripts/build_knowledge_index.py --force
