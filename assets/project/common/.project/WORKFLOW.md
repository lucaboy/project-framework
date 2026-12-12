# Working protocol

Answer read-only questions directly from evidence. For changes, define a verifiable outcome per task. Reuse decisions and authorization. Follow `AGENTS.md` for language and `.project/INTEGRATIONS.md` for access.

## 1. Request and ownership

Reuse the matching tracker issue. Offline, check existing checkpoints and branches for a free `LOCAL-…` ID. Reconcile it with the tracker when connected. Verify the site, project key and owner before using an authorized secondary board. A map link grants no authority.

For missing issues use `.project/TEMPLATES.md`. Within authorized scope, `automation.tracker` determines the convention.

- `guided` creates the requested issue. For initiatives create an epic, propose the plan, then create tasks after approval.
- `automatic` also creates task issues without waiting for plan approval.
- `manual` proposes issues for confirmation.

Read the current owner and status. If another owner is active, coordinate before editing. When authorized, claim using conditional updates where supported, assign, transition and comment Started. Read back ownership and state. With shared accounts identify the session and branch and agree on one claimant. Neither a checkpoint nor a sequence of service calls provides distributed locking.

Preserve human content through targeted edits. Deletion, permission changes and messages require explicit authorization.

## 2. Execution

Check the remote, target branch, base commit, local edits and existing task worktrees. `status --text` uses local refs. Preserve other work. Start an isolated task branch from the verified base. Run `git -C repos/NAME` for components.

| Deliverable | Evidence |
| --- | --- |
| Content, design proposal or prototype | Inspect the actual artifact and relevant variants. Record a reference with `--domain ui` or another appropriate domain and `--evidence`. Skip unrelated builds. |
| Software, including CSS, templates and UI behavior | Use the software domain and run `python3 scripts/project.py verify`. Select workspace components with `--repo NAME` or `--repo NAME=PATH`. For UI also test relevant viewports and interactions. |
| Integration or deployment | Check the combined flow and identify the revision served in the requested environment. |

Inspect `verified_now`, `not_verified` and individual results. A partial run covers only named checks. Rerun after interruption, a worktree switch or changes to sources, checks or environment. Committing identical sources in place preserves the proof. Diagnose failures before retrying. Substantiate pre-existing failures with a comparable baseline.

Request independent review for behavioral changes using `.project/REVIEW.md`. A focused self-check suffices for routine editorial work unless project rules require more.

## 3. Initiatives and parallel work

Link the plan, dependencies and implementation checklists in the agreed format. Reuse approval and respect agreed milestones. Version shared contracts first. Use OpenSpec and archive workflows only when selected.

Split independent scopes. Tell contributors their result, owned paths, starting revision, shared assumptions, allowed actions and acceptance check. Use separate worktrees for concurrent writers. Name one integrator for shared contracts, migrations, lockfiles, generated files, tracker transitions and workspace metadata. Isolate ports, test data and services as needed. Local locks cover one checkout only.

Collect branches, commits, local edits, results, skipped checks and unresolved decisions. Compare conflicting reports against actual checkouts. The integrator reviews the combined diff and reruns affected checks after integration or relevant base changes.

## 4. Documentation

Maintain applicable contracts and diagrams with code. For Confluence, use merged technical sources or registered authoritative pages. Without it, maintain the chosen documentation locally.

1. Update the source to describe current behavior.
2. Register once with `python3 scripts/project.py doc --id ID --type api --title "..." --source repos/backend/docs/openapi.yaml --apply`. Other types include `flow`, `infrastructure` and `other`. For a Confluence-only source use `--page-url` without `--source`.
3. After merge apply the quality gate in `.project/TEMPLATES.md`. Publish in the confirmed language, read back and inspect diagrams. Then attest the source hash with `project.py doc --id ID --page-url URL --published --apply`.

`project.py docs` identifies stale sources. `page_authoritative` only indicates registration. Changing the source path or page URL invalidates publication evidence.

For `automation.documentation=guided`, update owned generated content within scope and propose new pages. `automatic` also creates pages. `manual` proposes all remote edits. Refresh the generated map when links change. Preserve surrounding guidance and human content.

## 5. Delivery

Within scope, push the branch, open a PR with issue, behavior, checks and review, update the tracker and checkpoint as `review`. A person owns the merge unless explicitly delegated. Verify the merged checkout before software `done`, align documentation and close the issue when acceptance conditions hold. For other deliverables record reviewed artifacts and evidence.

Distinguish local checks, review, merge, CI, deployment and user-visible behavior per destination. At milestones report blockers and what would resolve them.

## 6. Checkpoints and handoff

Refresh the existing checkpoint at milestones, interruptions or handoff. Include failed or skipped checks and the next action. Keep raw logs, credentials and machine paths local.

```sh
python3 scripts/project.py checkpoint --task APP-123 --owner codex-session-1 \
  --summary "Password reset" --status in_progress \
  --completed "Defined API contract" --next "Implement and test single-use token" --apply
```

`docs/tasks/APP-123.json` holds current state within 200 words. Repeat the verification selectors for each affected repository. Software `review`/`done` requires current passing proof. Other domains require `--evidence`, checked only for presence. Coordinate ownership changes in the tracker before `--transfer-from`.

For cross-computer handoff, commit code before refreshing the checkpoint. Within scope, push both branches and confirm retrieval before transferring ownership. Flag unpublished work and null `git_head` values. Recipients run `doctor`, recover `git_branch` and `git_head` from `revision` and `repository_revisions`, restore dependencies and access, then verify the recovered checkout.
