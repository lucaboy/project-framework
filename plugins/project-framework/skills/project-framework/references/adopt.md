# Start or adopt a project

## Choices

| Option | Use it when |
| --- | --- |
| `--kind single` (default) | One repository |
| `--kind workspace` | A coordination repository for several application repositories, see [workspace.md](workspace.md) |
| `--kind component` | An application repository that belongs to a workspace |
| `--adopt` | The directory already has content |
| `--profile web` | You want frontend, backend and infrastructure listed as areas to map in the documentation index |

GitHub supports GitHub Issues or Jira. Bitbucket and GitLab support Jira. For another tracker keep the project's own convention and say which operations have no adapter. Do not move repositories, issues or documents as a side effect.

Check `options.default_branch` in the preview and use `--default-branch NAME` to correct a guess.

## What adoption changes

For a single repository or workspace, `init --adopt` preserves existing code and pipelines. Review the `adoption` section of the preview for files it merges or preserves.

- It appends a marked section to existing `README.md`, `AGENTS.md`, `AGENTS.override.md`, `CLAUDE.md` and `.gitignore` where needed. A Claude file that already imports `AGENTS.md` stays unchanged. For a README in another format, follow the warning about adding directions manually.
- It merges session hooks into existing client settings and adds Claude deny rules.
- It creates a missing `docs/INDEX.md` with up to 40 Markdown documents found during setup. It records manifests and review items in `.project/adoption.json`. It never runs project scripts.

For a [component](workspace.md#setup), only the short instructions, manifest and license are installed. Check the preview for notes. Components have no adoption review file or local `project.py`.

Resolve blocking collisions before retrying. Check for reserved paths, malformed client settings, UTF-16 instructions, symbolic links, submodules and files omitted by sparse checkout. If `CLAUDE.md` links to `AGENTS.md`, propose a regular file containing `@AGENTS.md`.

## After the preview

1. **Ignored files.** A warning that the project ignores a managed file means the file would be missing from every other computer. Agree on an exception in `.gitignore` before applying. If new rules hide untracked files, use `git add -f` only for files others need that hold no secret.
2. **Conflicting instructions.** Compare the new section with the existing rules. Keep project rules outside the markers. Move rules shared by all agents from `CLAUDE.md` to `AGENTS.md`, because Codex does not read the first.
3. **Release archives.** `AGENTS.md`, `CLAUDE.md`, `.project/`, `docs/tasks/` and `scripts/project*.py` may need excluding. Check what a merge into the main branch publishes before proposing the PR.
4. **Checks.** Put the commands people already run into `.project/config.json` as argument arrays, for example `[["npm", "test"]]`. A command that needs a shell must name it. Never put credentials in arguments.
5. **CI.** An existing pipeline is preserved. On GitHub a workflow `ci.yml` is added unless a file with that name exists. Use one workflow for runtime setup, dependencies, full history (`fetch-depth: 0` on GitHub), `project.py doctor`, application checks and finally `trace`. Workspace CI skips application checks. For a proposal pass the target ref to `trace --base REF` as in the [GitHub](../assets/project/github/.github/workflows/ci.yml), [GitLab](../assets/project/gitlab/.gitlab-ci.yml) or [Bitbucket](../assets/project/bitbucket/bitbucket-pipelines.yml) template.
6. **History.** Tracking starts at the commit that lands the setup, so earlier changes are not judged. Adopted projects start with `tracking.mode` `report`. Propose `required` once the team knows the rule.
7. **Documentation.** Check that the listed documents still describe the project. Take outdated ones out of the table and name them to the user, but do not delete them. Then remove the "not checked" line. If decision records already have a folder, for example `docs/adr/`, keep using it and name it in `docs/INDEX.md` and in `AGENTS.md` outside the markers. `report` lists only `docs/decisions/`. Offer [onboarding.md](onboarding.md) when knowledge exists only in notes or code.

Set `status` to `reviewed` in `.project/adoption.json` only with the checks performed and their results in `evidence`.

## OpenSpec

Optional, for projects that choose specification-driven planning. An existing planning format is fine. Add the OpenSpec files with the option `--openspec` of `init`, or later of `update`. Preview with `project.py openspec`. Adding `--apply` installs the version pinned in the lockfile under `.project/local/`, without install scripts, and adds its workflows for Codex and Claude Code. It needs Node 22.12 or later and npm. Run it through `project.py spec <arguments>`. An archived change holds its own reasons; use `docs/decisions/` for choices that span several changes. On a new computer repeat `openspec --apply`.
