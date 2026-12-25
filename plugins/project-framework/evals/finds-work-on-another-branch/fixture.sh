#!/usr/bin/env bash
set -euo pipefail
export GIT_AUTHOR_NAME=Fixture GIT_AUTHOR_EMAIL=fixture@example.invalid
export GIT_COMMITTER_NAME=Fixture GIT_COMMITTER_EMAIL=fixture@example.invalid
git init -q -b main .
mkdir -p docs/tasks && echo "# App" > README.md
# An older record on the main branch: the newer one on the task branch must win.
cat > docs/tasks/GH-12.json <<'JSON'
{"id":"GH-12","summary":"Password reset","domain":"software","owner":"laptop-session","status":"in_progress",
 "updated_at":"2026-12-18T09:00:00+00:00","completed":[],"blockers":[],"next_action":"Implement signed URLs",
 "evidence":[],"repositories":[],"revision":{"git_branch":"main"},"repository_revisions":{},"verification":null}
JSON
git add . && git commit -qm "Initial import"
git checkout -qb gh-12-reset
cat > docs/tasks/GH-12.json <<'JSON'
{"id":"GH-12","summary":"Password reset","domain":"software","owner":"laptop-session","status":"in_progress",
 "updated_at":"2026-12-20T10:00:00+00:00","completed":["Defined API contract"],"blockers":[],
 "rejected":["Signed URL: expires before slow mail arrives"],"next_action":"Implement and test single-use token",
 "evidence":[],"repositories":[],"revision":{"git_branch":"gh-12-reset"},"repository_revisions":{},"verification":null}
JSON
git add . && git commit -qm "Password reset contract

Task: GH-12"
git update-ref refs/remotes/origin/gh-12-reset HEAD
git checkout -q main && git branch -qD gh-12-reset
