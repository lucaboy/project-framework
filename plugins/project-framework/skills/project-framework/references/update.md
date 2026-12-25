# Update an installed project

Updating the skill or plugin leaves projects on their recorded version. Update each repository on its own branch, from a committed state.

If you installed a preview from Git with the same version as the release, Claude Code may report that you are up to date. For a user installation, refresh the marketplace, reinstall with data preserved and start a new session.

```sh
claude plugin marketplace update project-framework
claude plugin uninstall project-framework@project-framework --keep-data
claude plugin install project-framework@project-framework
```

## Steps

Run the generator from the installed skill, replacing `<directory>` with the checkout root. The first command compares the working files and HEAD with the tracked upstream. Use `--target REF` to select another local target. Inspection never fetches.

```sh
python3 <skill>/scripts/framework.py inspect <directory>
python3 <skill>/scripts/framework.py update <directory>
```

1. **Review the plan.** Check `from_version`, `to_version`, `files`, `missing_managed_files`, `warnings`, `new_settings` and `unfilled_stubs`. Resolve [conflicts](#conflicts) before applying the update.
2. **Apply.** Repeat the update with `--apply`. Add chosen settings manually to `.project/config.json`. Existing project settings, pipelines, documents outside managed sections and checkpoints stay in place.
3. **Verify.** Review the Git diff, run `python3 scripts/project.py doctor`, then `python3 scripts/project.py verify` and the project's own tests. Check scripts that depend on command output or exit codes. Components use their own checks. For workspaces see [component checks](workspace.md#checks-and-concurrent-work).
4. **Confirm delivery.** Compare against each intended target before merging. After merge, check `.project/template-state.json` on that target.

Downgrades are refused. For a component, `update --workspace-url URL` adds the workspace address.

## Conflicts

A managed file or section changes automatically only if the project never edited it. Conflicts can also indicate a damaged marker, deleted file or blocked path. The update leaves project files untouched until all conflicts are resolved.

For overlapping edits the preview shows each diff and whether Git can merge the changes cleanly. With conflicts still open, `--apply` saves suggestions in `.project/local/update/`. Check the `merges` field for the incoming version (`.incoming`), original version (`.base`) and proposed merge (`.merged`). A missing base prevents a three-way merge. Compare the incoming file with the project copy manually. A later run preserves a changed merge suggestion under a numbered name such as `.merged.1` and lists it as `earlier`.

1. Decide what the local edit was for. If it is a project rule, move it out of the managed file, for example to `AGENTS.md` outside the markers.
2. Edit the project file so that it holds the result you want, starting from `.merged` if there is one.
3. Preview again. Add `--keep PATH` only for a file that is still listed as a conflict, then `--apply`. `--keep` records the new version as the base and leaves your file as it is. Upstream changes you left out are not offered again until the next upstream change.

`warnings` names a removed section, `missing_managed_files` a deleted file. `--restore PATH` writes it again. If the standard also changed it, use `--keep PATH` to leave it out. Repair damaged marker lines as the message shows. GitLab projects set up before 1.2 used project-specific adapters, so their first update treats every difference as a conflict.

## From 1.x to 2.0

- `scripts/project_history.py` is new. Tracking starts at the commit that lands the update, so earlier changes are not judged. Until `tracking` is added to `.project/config.json`, gaps are reported and never fail.
- Before switching branches, back up untracked and edited checkpoints. Check `git status --short -- docs/tasks` and inspect the task branches. Keep existing filenames. Resolve duplicate IDs before saving another handoff.
- CI files and client settings belong to the project. Compare the hooks and pipelines with the [provider templates](adopt.md#after-the-preview). Fetch full history and put `trace` after the other checks so it cannot hide their results. A passing `doctor` in report mode does not establish that the pipeline runs `trace`.
- Topic pages that were never filled in (`PRODUCT.md`, `UI.md` and similar) are listed in `unfilled_stubs`. Fill them in or remove unused pages and their index entries. Pages the project edited are left alone.
- The project README is no longer a description of the framework. In an existing one only the marked section from adoption changes. If it still opens with the framework's first-use steps, propose a new one about the project.
- If you use OpenSpec, run `python3 scripts/project.py openspec --apply` on each computer after updating to install the patched `cross-spawn` dependency from the new lockfile. A project that does not use OpenSpec can delete `.project/tooling/` and `.project/dependencies.json`. Updates then leave them out.

## Language

`content_language` covers the tasks and documents people write. Managed instructions and command output are in English. Review proposed replacements and conflicts for files translated locally. Keep project text outside managed sections. If a project-owned OpenSpec configuration fixes another language, align that rule by hand.

## Recover an interrupted run

`init` and `update` save their plan in `.project/local/framework-pending.json` before writing. If a write fails, the output says `interrupted` and lists what is missing. Remove the cause first.

```sh
python3 <skill>/scripts/framework.py recover <directory>
python3 <skill>/scripts/framework.py recover <directory> --apply
```

Recovery completes the saved plan even if the skill has changed since. If a file matches neither the original nor the planned content, recovery stops before writing. Save your later edits separately, restore one of the two states, recover, then reapply the edits. Do not edit or delete the journal. It can contain existing configuration text. Check that Git ignores it before staging files.
