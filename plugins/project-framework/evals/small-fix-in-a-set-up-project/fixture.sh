#!/usr/bin/env bash
# A project that already uses the framework, with an unrelated open task.
set -euo pipefail
export GIT_AUTHOR_NAME=Fixture GIT_AUTHOR_EMAIL=fixture@example.invalid
export GIT_COMMITTER_NAME=Fixture GIT_COMMITTER_EMAIL=fixture@example.invalid
plugin="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
git init -q -b main .
python3 "$plugin/skills/project-framework/scripts/framework.py" init . --name "Orders" \
  --provider github --tracker github --default-branch main --apply > /dev/null
echo '<footer>Copyrigth 2026</footer>' > index.html
mkdir -p docs/tasks
cat > docs/tasks/GH-7.json <<'JSON'
{"id":"GH-7","summary":"Remove old orders storage","domain":"software","owner":"Ada via Codex","status":"in_progress",
 "updated_at":"2026-12-20T10:00:00+00:00","completed":["Copied the data"],"blockers":[],
 "next_action":"Drop the legacy_orders table","evidence":[],"repositories":[],
 "revision":{"git_branch":"main"},"repository_revisions":{},"verification":null}
JSON
git add . && git commit -qm "Set up the project"
