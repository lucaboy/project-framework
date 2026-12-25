#!/usr/bin/env bash
set -euo pipefail
export GIT_AUTHOR_NAME=Fixture GIT_AUTHOR_EMAIL=fixture@example.invalid
export GIT_COMMITTER_NAME=Fixture GIT_COMMITTER_EMAIL=fixture@example.invalid
git init -q -b main .
printf 'import sqlite3\nDB = sqlite3.connect("orders.db")\n' > app.py
git add . && git commit -qm "Add storage"
