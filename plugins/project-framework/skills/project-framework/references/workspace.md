# Multi-repository projects

A workspace coordinates work across application repositories. Each application keeps its own history and pipeline.

| Location | Contents |
| --- | --- |
| Workspace (`--kind workspace`) | Workflow, repository registry/checks, language preference, shared plans (OpenSpec when selected), checkpoints and document index |
| `repos/<name>/` | Independent application clones, ignored by the workspace Git repository |
| Component (`--kind component`) | Short AGENTS instructions, CLAUDE import, template manifest and template license. No project helper scripts. |
| Optional Confluence hub | Human context plus generated Project map child pointing to the workspace and component documents |

Start the agent at the workspace root for cross-repository work. When opened independently, a component cannot assume its parent workspace instructions are loaded, particularly in cloud sessions. Its short instructions and real verification entry point must be sufficient to operate safely.

When starting in a folder of sibling clones, run `framework.py inspect <directory> --task ID`. Read each relevant component's workspace link, confirm the remote and match the task branch and commit. When the coordination checkout is missing, read or clone its exact remote when accessible. Continue component-local work using its own instructions when it is unavailable. Avoid initializing a replacement workspace in the parent folder. A missing coordination repository does not prevent component tests or a local handoff.

## Setup

For an existing sibling clone, inspect its canonical remote, current branch and uncommitted changes. When the registry path is empty, the maintainer can keep that layout by adding a linked worktree there. For a workspace with `backend` registered, substitute actual absolute paths and an existing commit.

```sh
git -C /path/to/existing-backend worktree add --detach /path/to/workspace/repos/backend HEAD
python3 scripts/project.py verify --repo backend=/path/to/existing-backend
```

The check runs against the original working files. The detached checkout provides the shared Git identity. Use the same selector for the checkpoint. A bare `--repo backend` tests the detached copy. Keep machine-specific paths local. Compare `git_branch` and `git_head` in every result with the task branch. If `repos/backend` already contains an independent clone, leave it in place and fetch the task revision there or run the component's own checks in its original checkout. Report unpublished changes at handoff.

1. Follow [the setup steps](../SKILL.md#set-up-a-project) with `--kind workspace`, usually `--profile generic`. Set purpose and confirmed content language. Define application checks per component. The workspace ignores top-level `commands`.
2. For each component establish existing/new/deferred. For new repositories suggest `<slug>-<role>` and confirm the remote destination before creation. Preview each registration and repeat with `--apply` to save it.

   ```sh
   python3 scripts/project.py repo --name backend --role "API and data" \
     --url https://github.com/ORG/REPOSITORY --commands '[["npm", "test"]]'
   ```

   When a component uses a different Git provider, pass its own `--provider github|bitbucket|gitlab` with its canonical URL. Preflight uses that provider for the component. Registration defaults to `main`, so pass `--default-branch NAME` for other branches.

   Prefer an existing script or Make target to copying pipeline internals. If checks do not exist, omit them and report the gap. `verify` lists it under `not_verified`.
3. `repos` shows status. `repos --apply` clones missing repositories using local Git credentials (`--ssh` selects SSH). `repos --update` works without `--apply`. It fetches only for clean default-branch checkouts with a matching upstream and fast-forwards to the fetched commit. Inspect `updates`, `missing` and `clone_attempts`. Intentionally skipped checkouts can yield `partial` with exit 0. Failed operations return 1. A local `synced` inventory alone cannot establish remote freshness.
4. Add short instructions to each component on a task branch. When the tracker is unavailable, `chore/project-standard` can be a temporary setup branch. Otherwise use the issue key.

   ```sh
   python3 <skill>/scripts/framework.py init repos/backend --name "Project name" \
     --kind component --workspace-url https://github.com/ORG/WORKSPACE --adopt
   ```

   Inspect the preview and add `--apply`. For an empty new repository omit `--adopt` and add `--git`. If the workspace URL is not known, add it later with `framework.py update repos/backend --workspace-url URL --apply`. Read adoption notes even though components have no separate adoption review file. Put the verification command and repository conventions in AGENTS.md outside the managed section. Link pipeline details instead of copying them.
5. Run `python3 scripts/project.py preflight` from the workspace to check the registry. Propose the workspace snapshot and component PRs. Inspect release triggers before merging instruction changes. Where needed, exclude AGENTS.md, CLAUDE.md and `.project/` from release archives while preserving required license notices for distributed template code. Link the workspace before the initial component PRs to avoid a second round. Regenerate the map when registry entries change. Offer [documentation onboarding](onboarding.md) for existing projects.

## Checks and concurrent work

`verify` checks configured cloned repositories. `verify --repo backend` selects one. Use `--repo backend=PATH` for its worktree and the same selector in the checkpoint. An external worktree selector must share the Git common directory of the registered checkout. For an independent sibling clone, run its component checks there and report its branch and commit. To produce workspace proof, retrieve that revision in the registered clone or a linked worktree.

If a URL is registered, verification, checkpoints and updates compare the branch's declared Git remote (falling back to origin when unset) with the registered host and namespace. Standard HTTPS and SSH forms and a trailing `.git` are equivalent. Local Git transport rewrites are outside this comparison. For aliases, custom ports or intentional forks, verify the relationship before using component-local checks. Preserve the registry and other users' remotes.

Concurrent checks on different repositories are supported. Within one workspace checkout, each component has one verification lock and one retained proof. Other clones have independent reports.

Generated workspace CI runs `doctor`, `trace` and `report` for the coordination repository. Each component's pipeline must execute its real checks. An empty workspace check set is not application verification.

Before merging across repositories, identify shared deployment targets, databases, locks and operational jobs. Independent repository pipelines do not imply independent releases. Record the delivery order and, when the target permits only one operation, wait for each release to finish before triggering the next. If a retry still finds the target occupied, inspect the actual owner or hand off the blocker. Do not remove locks or repeatedly rerun unchanged jobs. Record merge, validation and deployment outcomes separately.

Coordinate edits to the shared document registry/plans/checkpoints. Separate application worktrees do not isolate workspace metadata. Use one metadata writer or separate workspace branches integrated before handoff. The tracker owns task assignment. Git/checkpoint conflicts require normal resolution. Keep component contracts with their code and shared cross-repository decisions in the workspace or their single registered authoritative page.
