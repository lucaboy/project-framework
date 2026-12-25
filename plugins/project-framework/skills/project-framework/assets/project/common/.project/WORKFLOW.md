# Working protocol

For small, reversible changes follow the short path in `AGENTS.md`. Otherwise use these steps within the user's authorization. Run commands from the project root. `project.py` below means `python3 scripts/project.py`.

## 1. Agree on the task

Reuse the matching issue. Use the Jira key (`APP-123`), `GH-12` for GitHub issue 12, or `LOCAL-name` offline. Once linked, rename the local record with `git mv docs/tasks/LOCAL-name.json docs/tasks/APP-123.json` and update its `id` in the same commit. Keep its summary so `trace` recognizes the move.

For missing issues use the [templates](TEMPLATES.md) and check `automation.tracker`. In `guided` mode create requested issues and propose a plan before splitting an initiative. In `automatic` also create the task issues. In `manual` only propose them.

Check the owner first. Coordinate with anyone active, claim the task in the tracker and read it back. A checkpoint or local lock cannot reserve the task.

## 2. Do the work

Check local edits, the target branch and existing worktrees. Start the task branch from the intended base and include the task ID in its name.

| Result | Evidence |
| --- | --- |
| Text, design, prototype | Inspect the artifact. Use `checkpoint --domain ui` or another appropriate domain and give a reference with `--evidence`. |
| Software, including CSS and UI behavior | Run `project.py verify` and check the requested behavior in its intended environment. |
| Integration or deployment | Check the combined flow and identify the revision actually served. |

`verify` runs the commands in `.project/config.json`. If missing, add the project's actual checks or keep the task `in_progress` and report the gap. In a workspace use the same `--repo NAME` or `--repo NAME=PATH` for verification and checkpoints, once per delivered repository. Compare `git_branch` and `git_head` with the intended revision. Rerun after changes.

Commit completed steps. Before the pull request, request an [independent review](REVIEW.md) of behavior changes. Say if none was possible.

## 3. Split parallel work

Give each writer a separate worktree, paths to edit, starting commit, shared assumptions and acceptance check. Name one integrator for contracts, migrations, lockfiles, generated files and tracker updates. The integrator reviews the combined diff and reruns affected checks.

## 4. Record why a change landed

Put `Task: APP-123` or the actual ID on its own line in the commit message. Without a task give a reason, for example `Task: none (corrects a broken guide link)`. Keep the line in a squash message or in each rebased commit. A branch name may help the proposal pass but can disappear at merge. A recognized pull request counts unless `tracking.accept_pull_requests` is false.

Run `project.py trace --text --base REF` against the target before merging. On the main branch use `project.py trace --text`. For a gap that already landed, get the reason from a person, run `project.py trace --explain SHA --reason "..." --apply` and commit the configuration with its own reason.

Record surprising or hard-to-reverse decisions in `docs/decisions/` using the [decision template](TEMPLATES.md). Cite the source or say the reason is unknown.

## 5. Keep documents current

Update documents on the same branch as the behavior they describe. Add new pages to `docs/INDEX.md`.

- Review the text against committed code. The covered paths must be clean. For example, run `project.py doc --id api --type api --source docs/api.md --covers src/api --reviewed --apply`. Repeat `--covers` for each path. The list replaces the old one.
- When committed content changes, `status` and `doctor` flag the document. Use the diff from `doctor` when available. Resolve discrepancies, then run `project.py doc --id api --reviewed --apply`.
- For Confluence follow [Integrations](INTEGRATIONS.md) and `automation.documentation`. After merge, publish and read back the page. Record a published copy with `project.py doc --id api --page-url URL --published --apply`. For a page that is itself the original, register its type and URL without a source or publication hash.

## 6. Deliver

Push the branch and open a PR with the issue, behavior, checks and review. Use a descriptive title. Set the tracker to its review state and save a checkpoint with `--status review --next "What remains after merge"`. A person merges unless they delegate it. Before a manual merge, check the target and its upstream, then update the clean target branch with `git pull --ff-only`.

Verify the merged revision. Save `--status done` and include it in the next change to the main branch. Report local checks, review, merge, CI, deployment and visible behavior separately.

## 7. Save and hand off

```sh
python3 scripts/project.py checkpoint --task APP-123 --owner "Ada via Codex" \
  --summary "Password reset" --completed "Defined API contract" \
  --rejected "Signed URL expires before delayed mail arrives" \
  --next "Implement and test single-use token" --apply
```

Keep the checkpoint within 200 words. `--completed` and `--rejected` accumulate unless you pass `--replace`. Repeat current blockers and evidence each time with `--blocker` and `--evidence`. Name the person and client as owner. Keep logs, credentials and machine paths out.

For `review` or `done`, software requires a current passing `verify`. Other domains need evidence. Pass `--domain software` if a design has become code. Keep closed records so older branches can see the outcome.

Commit the code, refresh the checkpoint, commit it, push the branch and confirm it arrived.

## 8. Continue recorded work

1. Run `git fetch`, then `project.py status --text`. If several tasks are open and the request names none, ask which one.
2. On the task branch read `docs/tasks/ID.json`. If `revision.git_head` is empty or absent from the branch, it may have been rebased. Compare `completed` with the code before drawing conclusions.
3. Revisit a rejected approach only if its reason no longer holds. Ask about intent when the record and code disagree.
4. Run `project.py verify`. After the user or tracker confirms a transfer, save with your `--owner` and `--transfer-from PREVIOUS`. Until then work locally, preserve the owner and ask before pushing.
