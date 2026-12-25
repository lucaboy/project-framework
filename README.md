# Project Framework

**Version 2.0.0 · MIT · Python 3.10 or newer**

Project Framework is a plugin for Codex and Claude Code. It keeps task handoffs, decisions and project instructions in Git so a teammate can pick up work from a fresh clone. Once a project is set up, anyone with Git and Python can use its scripts without installing the plugin.

| Skill | When to use it | Example request |
| --- | --- | --- |
| [project-framework](plugins/project-framework/skills/project-framework/SKILL.md) | Set up or update a project, document a codebase or coordinate repositories | “Preview how you would adopt this repository. Keep our tools and leave all files unchanged.” |
| [resume-project-task](plugins/project-framework/skills/resume-project-task/SKILL.md) | Continue a task or prepare a handoff | “I started APP-123 on another computer. Find the latest checkpoint and tell me what remains.” |

## Install

Choose one method per client. Installing both a plugin and a local copy makes each skill appear twice.

### Codex CLI

```sh
codex plugin marketplace add lucaboy/project-framework
codex plugin add project-framework@project-framework
```

### Claude Code

Run this in a Claude Code session.

```text
/plugin install project-framework --marketplace lucaboy/project-framework
```

Open a new session after installing. If a skill does not start automatically, type `$` in Codex and select it, or use `/project-framework:project-framework` or `/project-framework:resume-project-task` in Claude Code.

### Copy the skills from a clone

From the root of this repository, preview the destination paths, then apply the plan.

```sh
python3 scripts/install_skill.py --client both
python3 scripts/install_skill.py --client both --apply
```

Use `--client codex` or `--client claude` for one client. To replace an older copy, add `--upgrade` to both commands. The installer keeps a backup outside the skills directory.

## Set up a project

Ask the agent to preview setup in your project. Tell it which Git host and tracker you use, which commands check your code and which language to use for documents. Review the proposed files and warnings before applying.

You can also run the generator from a clone of **this repository**. This example previews adoption of an existing GitHub repository that uses GitHub Issues. Replace `/path/to/orders` with its root.

```sh
python3 plugins/project-framework/skills/project-framework/scripts/framework.py init /path/to/orders \
  --name Orders --provider github --tracker github --adopt
```

- For a new project, use an empty destination and replace `--adopt` with `--git`.
- For an existing installation with `.project/template-state.json`, follow [Update](#update).
- To write the proposed changes, repeat the command with `--apply`. Review the diff, set the project purpose and check commands in `.project/config.json`, then commit setup separately.

[Adoption](plugins/project-framework/skills/project-framework/references/adopt.md) preserves existing code and documents, adds marked sections to shared files and merges client settings. Check the CI plan carefully. If you already have a pipeline, integrate the checks there. For several repositories, see the [workspace guide](plugins/project-framework/skills/project-framework/references/workspace.md).

## Work in a configured project

Run these commands from the **project root**. On Windows, use `python` or `py -3` in place of `python3`.

| Command | Result |
| --- | --- |
| `python3 scripts/project.py status --text` | Shows the checkout, recent checks and open tasks on known branches. Run `git fetch` first to refresh remote-tracking branches. |
| `python3 scripts/project.py report` | Prints a Markdown summary of tasks, recent changes, decisions and documents to review. |
| `python3 scripts/project.py doctor` | Checks setup, local links and documentation. Read warnings even if it exits successfully. |
| `python3 scripts/project.py verify` | Runs the configured commands immediately and records the result locally. Review those commands before running them. |
| `python3 scripts/project.py trace --text` | Follows the current tip and lists changes missing a task, accepted pull request or explanation. Use `--base origin/main` to check a proposal against that target. |

The project README and `docs/INDEX.md` point readers to the documentation. `AGENTS.md` and `CLAUDE.md` give agents shared instructions. Record lasting decisions in `docs/decisions/`. To hand off work, commit the changes, save the next step in a checkpoint under `docs/tasks/`, then commit the checkpoint and push the branch. A new clone can only find work that reached the remote.

## Checks and limits

Tracking starts with the setup commit. New projects default to `required`, which fails the check on unexplained changes. Adopted and upgraded projects default to `report`, which lists gaps. To enforce the check, set `tracking.mode` to `required` in `.project/config.json`, run `trace` in CI with full history, require the check on your Git host and restrict direct pushes. Check the resulting history after merging. See [verification and tracking](plugins/project-framework/skills/project-framework/references/verification.md).

The plugin itself has no hooks. Setup adds a session summary to the project. For a quick start it checks up to 60 recent branch refs. Run `status` or `report` to scan all available branches. Hook activation depends on client settings, trust and shell support. On Windows, Claude Code needs a compatible shell such as Git Bash.

The Python scripts use the standard library. Cloning, fetching, live GitHub checks and optional OpenSpec installation use the network. Project-defined checks can also contact external services. The framework does not push commits, open pull requests or publish pages for you.

## Supported tools

Use GitHub with GitHub Issues or Jira, or GitLab and Bitbucket with Jira. [Confluence](plugins/project-framework/skills/project-framework/references/integrations.md) and [OpenSpec](plugins/project-framework/skills/project-framework/references/adopt.md#openspec) are optional. See [validation results and limits](VALIDATION.md) for tested environments.

## Update

Update the plugin in your client or [upgrade the copied skills](#copy-the-skills-from-a-clone). If Claude Code already has a pre-release copy labelled 2.0.0, refresh the marketplace and reinstall the plugin as described in the [update guide](plugins/project-framework/skills/project-framework/references/update.md). Then update each configured project on a separate branch. From a current clone of this repository, preview the plan.

```sh
python3 plugins/project-framework/skills/project-framework/scripts/framework.py update /path/to/project
```

Review conflicts and local edits before repeating with `--apply`. For the 1.x migration, including manual CI changes and OpenSpec, read the [upgrade notes](CHANGELOG.md#upgrade-from-1x) and [update guide](plugins/project-framework/skills/project-framework/references/update.md).

## Contribute

See [Contributing](CONTRIBUTING.md) for tests and release steps, and [Technical references](docs/SOURCES.md) for official documentation.

[MIT license](LICENSE). Generated projects include the template license in `.project/LICENSE`. Your code keeps its own license.
