---
name: resume-project-task
description: "Resume or hand off work recorded in a Git project. Find the checkout, branch and checkpoint for an issue, continue work started in another chat, on another computer or in another AI client, or save the state for whoever continues. Excludes starting a new feature, reviewing a pull request and continuing the current chat."
license: MIT
compatibility: Requires Git and Python 3.10 or newer.
---

# Resume or hand off a project task

Use the checkpoint to find the work. Compare it with the code, tracker and current checks. For a status question, stop after inspection. Distinguish recorded progress from work you verified. Leave the branch and files untouched.

## Resume

1. **Find the repository.** Follow the link in the issue or project hub. For sibling clones, inspect their parent directory. Leave existing checkouts and worktrees intact. Do not initialize a replacement workspace or run `init` where `.project/template-state.json` exists.
2. **Find the task branch.** When network reads are in scope, run `git fetch` in the relevant repository. Otherwise mention that local refs may be stale. Use the sibling skill's script in `../project-framework/scripts/` with the actual directory, task ID and target branch. Omit `--target` to compare each checkout with its upstream.

   ```sh
   python3 /path/to/project-framework/scripts/framework.py inspect /path/to/checkout --task APP-123 --target origin/main
   ```

   Read `task_branches` and `worktrees`. Inspection lists up to 20 matching refs per checkout, ordered by commit date. In a project with version 2 or later, `python3 scripts/project.py status --text` also lists open tasks on other known branches. Check any limits it reports. GitHub issue 12 normally uses `GH-12`. Older projects may have kept `12.json` or a different letter case.

   With Git alone, use `git log --all --source --oneline -- docs/tasks/APP-123.json` to locate changes to the record. Read it at each candidate tip with `git show REF:docs/tasks/APP-123.json`. Compare `updated_at`, status and any uncommitted copy before choosing the next step. Without a checkpoint, use the issue, pull request and diff. Mark gaps explicitly.
3. **Check ownership before editing.** Read the issue and latest comments. Coordinate with an active owner. A missing or old checkpoint says nothing about availability.
4. **Verify the work.** Check local edits first. Use the appropriate checkout for the task branch. Test whether it contains the recorded `revision.git_head` with `git merge-base --is-ancestor SHA HEAD`. Repeat for each entry in `repository_revisions` in a workspace. If `git_head` is missing or unreachable, the branch may have been rebased, history may be incomplete or work may still be on the original computer. Compare `completed` with the code and read later changes. Revisit a `rejected` approach only if its reason no longer holds.
5. **Run fresh checks.** In a configured project, run `python3 scripts/project.py doctor`, restore dependencies and run `python3 scripts/project.py verify`. Otherwise use the project's own checks. Report the task, branch, revision, progress, discrepancies, checks, blockers and next action before continuing.

## Hand off

If the project lacks the scripts, return the handoff in chat or add it to the issue or pull request when authorized. Skip the checkpoint commands.

1. Commit the requested work on its task branch when authorized. Include the real task ID, for example `Task: APP-123`, in the message. Keep unrelated edits out.
2. Preview the checkpoint. Record completed work, rejected approaches and reasons, remaining blockers, open questions and the next concrete action. Keep credentials and machine paths out. The example uses 2.x. On a 1.x branch check `checkpoint --help` and put rejected approaches in the handoff if `--rejected` is unavailable.

   ```sh
   python3 scripts/project.py checkpoint --task APP-123 --owner "Ada via Codex" \
     --summary "Password reset" --completed "Defined API contract" \
     --rejected "Signed URL expires before slow mail arrives" \
     --blocker "Waiting for test mailbox" --next "Test single-use token"
   ```

   Resolve warnings about newer records before repeating with `--apply`. For an agreed transfer, use `--transfer-from` with the exact previous owner. In a [workspace](../project-framework/references/workspace.md), pass the same `--repo` selectors to verification and checkpointing.
3. Commit the checkpoint with the task ID. When pushing is in scope, push the branch and compare `git rev-parse HEAD` with the destination branch's SHA from `git ls-remote origin refs/heads/BRANCH`. Use the actual remote and branch.
4. Update the tracker when authorized. Identify unpushed commits, stashes and local prerequisites that the next person will need.
