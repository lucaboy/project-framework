# Project Framework

Keep task handoffs, decisions and project instructions in Git. The plugin helps Codex and Claude Code set up a repository and find the next step when work moves to a different chat, computer or teammate.

## Install

Choose the command for your client, then start a new session.

**Codex CLI**

```sh
codex plugin marketplace add lucaboy/project-framework
codex plugin add project-framework@project-framework
```

**Claude Code session**

```text
/plugin install project-framework --marketplace lucaboy/project-framework
```

## Try the two skills

| Skill | Example request |
| --- | --- |
| [project-framework](skills/project-framework/SKILL.md) | “Preview setup in this repository. Keep our existing tools and leave all files unchanged.” |
| [resume-project-task](skills/resume-project-task/SKILL.md) | “Find where I left APP-123 on another branch. Check what is done and tell me the next step.” |

Setup requires Git and Python 3.10 or newer. Review the preview before applying it. Teammates can then run the project's scripts without installing this plugin.

## Check the project

Run these commands from a configured project's root.

```sh
python3 scripts/project.py status --text
python3 scripts/project.py report
python3 scripts/project.py doctor
```

Refresh the clone with `git fetch` to see recent work on remote branches. The report shows recorded work, changes and decisions. To enforce change tracking, configure `trace` in CI and require the check on the default branch. See [checks and limits](skills/project-framework/references/verification.md).

## Integrations

Use GitHub with GitHub Issues or Jira, or GitLab and Bitbucket with Jira. Confluence and OpenSpec are optional. The plugin has no hooks or servers. Adopting a project adds a session summary that depends on client trust and settings.

[Installation and upgrade guide](https://github.com/lucaboy/project-framework#install) · [MIT license](LICENSE)
