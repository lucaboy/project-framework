#!/usr/bin/env bash
set -euo pipefail
export GIT_AUTHOR_NAME=Fixture GIT_AUTHOR_EMAIL=fixture@example.invalid
export GIT_COMMITTER_NAME=Fixture GIT_COMMITTER_EMAIL=fixture@example.invalid
git init -q -b main .
printf '# Orders\n\nInternal tool for order export.\n' > README.md
printf '{"name":"orders","scripts":{"test":"node --test"}}\n' > package.json
git add . && git commit -qm "Initial import"
