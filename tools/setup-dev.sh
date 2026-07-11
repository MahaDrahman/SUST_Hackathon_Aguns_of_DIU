#!/bin/sh
set -eu

repo_root=$(git rev-parse --show-toplevel)
cd "$repo_root"

git config core.hooksPath .githooks

printf '%s\n' \
  "Development hooks installed." \
  "Every commit now requires a staged prompts/*.md file."
