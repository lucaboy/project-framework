# Changelog

This project follows [semantic versioning](https://semver.org). Check the upgrade steps before moving to a new major version.

## 2.0.0 - 2026-12-26

Two skills now help teams resume work across chats and computers, track the reasons for changes and keep project documentation current.

### Upgrade from 1.x

- **Installation.** Choose the [marketplace plugin](README.md#install) or a local copy. When switching to the plugin, move old copies out of the skills directories to avoid duplicates. To upgrade copied skills, preview `python3 scripts/install_skill.py --client both --upgrade`, then repeat with `--apply`. The installer backs up the old copies.
- **Projects.** On a branch in each project, preview `python3 plugins/project-framework/skills/project-framework/scripts/framework.py update /path/to/project` from this repository. Review the plan before adding `--apply`. Project documents, settings and CI files stay in place. Add full Git history and the `trace` step to your pipeline. See the [update guide](plugins/project-framework/skills/project-framework/references/update.md#from-1x-to-20).
- **OpenSpec.** If the project uses OpenSpec, run `python3 scripts/project.py openspec --apply` after updating on each computer to install the patched `cross-spawn` dependency. OpenSpec stays at 2.0.0.
- **Automation.** Update paths to `framework.py` in scripts that call this package. It now lives in `plugins/project-framework/skills/project-framework/scripts/`.

### Added

- `project.py trace` flags changes without a task, accepted pull request or explanation. It also flags unexplained deletions of unfinished checkpoints. Tracking begins when the setup lands. New projects fail the check on gaps. Adopted and upgraded projects report gaps by default. See [merge handling and limits](plugins/project-framework/skills/project-framework/references/verification.md#trace).
- `project.py report` produces Markdown covering open work, recent changes, decisions and documents to review. The CI templates use the GitHub job summary or a GitLab or Bitbucket artifact.
- `project.py status --text` and `report` check all known local and remote-tracking branches for tasks. The automatic session summary reads up to 60 recent branches. Status shows blockers, unpublished commits, detached work, stashes, tasks finished elsewhere and merged reviews still awaiting closure.
- Checkpoints retain the local summary, domain, completed steps and rejected approaches by default. They also carry forward rejected approaches from a newer record on another branch. `--replace` resets the completed and rejected lists. The next step carries forward unless the task is done. Switching clients under the same owner needs no transfer.
- `project.py doc --id ID --covers PATH --reviewed --apply` records which paths an existing document describes. Subsequent changes to those paths trigger a review reminder.
- `doctor` warns about broken local links, unfinished sections, missing CI checks, branch mismatches and ignored managed files.
- Short decision records in `docs/decisions/`, a [task handoff skill](plugins/project-framework/skills/resume-project-task/SKILL.md) and a [guide to reviewing agent behavior](plugins/project-framework/skills/project-framework/references/review.md).

### Changed

- New projects get a project-specific README and no empty topic pages. Adoption lists existing documents.
- The session hook summarizes the checkout and recorded work. Small, reversible changes can proceed without an issue or checkpoint.
- New projects add OpenSpec only with `--openspec`. Updates retain existing OpenSpec files.
- Page and diagram templates moved to the skill. Issue, decision and comment templates stay in the project.
- Update conflicts include the original version and a proposed merge when Git history provides the base.

### Fixed

- A Claude Code worktree under `.claude/worktrees/` no longer invalidates verification of the main checkout.
- Adoption warns about ignored files, recognizes more Git remote formats and asks for the main branch when it cannot identify it. A file blocking a required directory stops setup before it writes.
- Adoption and update flag pre-existing edits and untracked files. They stop before overwriting local work, crossing submodules or replacing paths omitted by sparse checkout or symlinks checked out as files. They preserve concurrent saves and edited merge proposals.
- Git ignores the recovery journal. `recover` removes only temporary files from the interrupted run and preserves edits to local ignore rules. After an interrupted upgrade, the installer identifies any backup and reports results per client.
- Checkpoint updates respect existing 1.x filenames and ownership checks across different spellings of a tracker ID. Conflicting filenames require reconciliation. A newer record on another branch still supersedes the local one when the task list is full.
- Inspection and handoffs recognize older GitHub issue numbers and case variants of configured tracker keys across branches. No file renaming is needed.
- Only readable task records count as checkpoint evidence for `trace`. The GitLab template checks detached merge requests using the current target branch's policy.
- The optional OpenSpec installation pins `cross-spawn` 7.1.2 to address [GHSA-ghv9-86vm-4v8m](https://github.com/advisories/GHSA-ghv9-86vm-4v8m) on Windows.
- `verify` retains full check logs, names files changed during the checks and no longer waits for a process left running in the background.
- `status` identifies damaged checkpoints while showing valid ones. Session hooks report failures.

## 1.3.0 - 2026-12-12

Read-only inspection of checkouts before resuming, verification of selected repositories in a workspace, stricter checks of Git remotes.

## 1.2.0 - 2026-12-02

GitLab support, optional suggestions of specialist skills, session checks that distinguish browser and connector.

## 1.1.0 - 2026-11-20

Packages for the Codex and Claude Code plugin directories, clearer recovery of credentials across devices.

## 1.0.1 - 2026-11-19

Board and handoff links survive when the project map is regenerated.

## 1.0.0 - 2026-11-16

First public release.
