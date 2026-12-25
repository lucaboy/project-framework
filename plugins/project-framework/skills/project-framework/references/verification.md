# What the checks mean

## `verify`

Runs the commands in `.project/config.json` without a shell and records a proof bound to this checkout, its sources, the commands and the verifier.

| Result | Meaning |
| --- | --- |
| `passed` | Every configured command succeeded on the recorded sources |
| `partial` | A workspace skipped components. See `not_verified` and `verified_now`. |
| `failed` (exit 1) | A check failed or sources or settings changed during the run |
| `not_configured` (exit 2) | No commands ran. Configure the checks or report the gap. |
| `incomplete` | Still running or interrupted. Rerun after interruption. |

A workspace run can return 0 with `partial` when you omit `--repo` and every skipped component lacks commands. Other partial runs return 2. A scoped pass covers only the selected repositories. The report can contain older results for others.

Committing the same sources in place keeps the proof valid. Another checkout, a changed file, command or timeout does not. Dependencies ignored by Git, environment variables and external services are outside the proof, so rerun when they change. The report names the full log under `.project/local/logs/`.

An uninitialized submodule blocks verification. Stopping a run ends the process tree it started, but this is not a sandbox.

## `trace`

By default `trace` follows the history of `HEAD` since setup. Use `--head REF` to inspect another tip or `--base REF` to treat the proposal against that target as one change. The proposal uses the target’s tracking settings when available.

| Kind | Counted when |
| --- | --- |
| Task | `Task: ID`, a key of the configured tracker or, when no reason is stated, a readable checkpoint changed with it |
| Pull request | The merge or squash message names it, unless `tracking.accept_pull_requests` is false |
| Exempt | `Task: none (reason)`, or a reason added later with `trace --explain` |
| Unlinked | None of these |

One named task can cover a whole merge. A merge that only brings main into another copy or branch, as `git pull` does, keeps the original changes listed commit by commit. For a rebase merge give each commit its own reason. Deleting the checkpoint of an unfinished task is reported too, unless a `Task: none (...)` line names that task, `trace --explain` covers the commit, or the same change adds the record under another ID with the same summary.

Exit 0 means no gaps or report mode. Exit 1 means gaps in `required` mode. Exit 2 means nothing was judged. Fetch full history if a shallow clone cuts the range.

### Before and after a merge

A proposal can pass as one unit and still leave a gap after a rebase or a squash that drops its reason. Keep the task or explanation in the final commit messages and run `trace` on the target branch after merging.

- GitHub repositories with a merge queue need a separate [`merge_group` trigger](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#merge_group). The template covers pull requests and pushes to the default branch.
- For a [GitLab merge request](https://docs.gitlab.com/ci/pipelines/merge_request_pipelines/), the template checks the first parent of a temporary merge. For a detached pipeline it fetches the current target branch in the target project. A job running in a fork or unable to fetch that branch stops with exit 2. Review the proposed code before running it in the target project.
- [Bitbucket Cloud](https://support.atlassian.com/bitbucket-cloud/docs/pipeline-start-conditions/) skips pull request pipelines for forks. Arrange a separate check before accepting those changes.

### Merging from another repository

- Keep Git's merge subject and explain the sync in the body, for example `Task: none (sync with upstream 4.2)`. You can also add it later with `trace --explain`. A `Task: ID`, or a reason in the later merge of a sync branch, is not enough. `git pull URL` needs `repository_url`.
- After a sync without a reason, explain the last merge to avoid listing earlier ones again.
- Give no reason to a merge that only brings the project's own main into your branch. From a remote that is not called `origin`, or from an old address, it would also cover what others landed.

### Scope and limits

Tracking starts at the commit that brought `scripts/project_history.py` to the main line. Merges with Git's own subject (`Merge branch 'main' ...`) do not move that point. If someone merged main under another subject, set `tracking.since` to the setup commit. If the setup was committed on main and only then merged with a pull, set it to that merge to exclude earlier work by others.

When you change the tracker or its key, keep the old key in `map_links` (`title`, `url`, `project_key`), so that earlier changes stay linked. When you change the Git host, set `tracking.since` to the last commit before the move.

For pending work write the reason in a commit message. To annotate a landed change, preview `python3 scripts/project.py trace --explain SHA --reason "Why it changed"` without `--base` or `--head`. Add `--apply` to save, then commit `.project/config.json` with its own reason.

The reason for an old change comes from a person or a source you can cite. If nobody knows, record that.

A branch that was rebased on main, or merged main under a subject of its own, and is then merged by hand into an old copy of main counts as one change together with everything it had received from main.

In a workspace, `trace` covers only the coordination repository and names the others. Only commits reachable from the selected tip count. This includes local commits that have yet to be pushed. The check cannot judge the quality of a reason or read issue and pull request descriptions. A pull request that edits the check itself runs its own edited version, so `guard_changed` lists such edits for the reviewer. To block unexplained changes, combine `required` mode with [branch protection](integrations.md#protect-the-main-branch).

## Documents

Use `project.py doc --id ID --covers PATH --reviewed --apply` on a registered document to store Git content IDs. Commit the covered files first. Repeat `--covers` for every path you want to retain, since the list replaces the old one. When a covered path changes, the document is listed for review. Compare the document with the new code before deciding what to edit. A document with a source and no published page is complete as it is.

## Checkpoints

`review` and `done` need a current passing `verify` for software and an `--evidence` reference for other domains. Check the evidence yourself. Local locks protect one checkout. Use the tracker to coordinate ownership across computers.
