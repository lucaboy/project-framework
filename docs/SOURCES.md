# Technical references

These links point to the specifications and maintainer documentation for the tools Project Framework uses. For results from this repository, see [Release validation](../VALIDATION.md).

## Agent instructions and plugins

| Task | Codex | Claude Code |
| --- | --- | --- |
| Load project instructions | [AGENTS.md and override precedence](https://learn.chatgpt.com/docs/agent-configuration/agents-md) | [CLAUDE.md and file imports](https://code.claude.com/docs/en/memory) |
| Define and discover skills | [Build skills](https://learn.chatgpt.com/docs/build-skills) | [Extend Claude with skills](https://code.claude.com/docs/en/skills) |
| Configure the session summary | [Hooks](https://learn.chatgpt.com/docs/hooks) | [Hooks reference](https://code.claude.com/docs/en/hooks) |
| Package and install plugins | [Plugin manifests and marketplaces](https://developers.openai.com/plugins/build/plugins) | [Install and manage plugins](https://code.claude.com/docs/en/plugins/install) |
| Submit to a directory | [OpenAI submission guide](https://developers.openai.com/plugins/deploy/submission) | [Claude submission guide](https://claude.com/docs/plugins/submit) |

The [Agent Skills specification](https://agentskills.io/specification) defines the shared directory structure and metadata. The [Claude Code evaluation reference](https://code.claude.com/docs/en/plugin-evals) defines the prompts, fixtures and graders used in [this plugin's evaluation cases](../plugins/project-framework/evals/).

## Git history and checkouts

| Question | Git reference |
| --- | --- |
| Which files differ from the index or the last commit? | [git status and its porcelain formats](https://git-scm.com/docs/git-status) |
| Which branches and commits can this checkout see? | [git fetch and remote-tracking branches](https://git-scm.com/docs/git-fetch) |
| Which paths and branches belong to linked worktrees? | [git worktree](https://git-scm.com/docs/git-worktree) |
| Which commits belong to a range or a first-parent history? | [git rev-list](https://git-scm.com/docs/git-rev-list) |
| How do fast-forward, squash and merge commits differ? | [git merge](https://git-scm.com/docs/git-merge) |

## Git hosting and CI

- **GitHub.** [Workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax) covers triggers and jobs. The [branch protection guide](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) explains required checks. The live preflight uses [gh api](https://cli.github.com/manual/gh_api) to query the [repository API](https://docs.github.com/en/rest/repos/repos#get-a-repository).
- **GitLab.** [Job rules](https://docs.gitlab.com/ci/jobs/job_rules/) control when pipelines run checks for merge requests and the default branch.
- **Bitbucket Cloud.** The [Pipelines configuration reference](https://support.atlassian.com/bitbucket-cloud/docs/bitbucket-pipelines-configuration-reference/) describes branch and pull request pipelines, clone depth and artifacts.

## Jira, Confluence and diagrams

- [Atlassian OAuth grants](https://developer.atlassian.com/cloud/confluence/oauth-2-3lo-apps/) describe how a client discovers accessible sites and scopes.
- [Rovo MCP setup](https://developer.atlassian.com/cloud/rovo-mcp/guides/getting-started/) and [supported tools](https://developer.atlassian.com/cloud/rovo-mcp/guides/supported-tools/) cover connections to Jira and Confluence. Check the actual account and destination before writing.
- [draw.io for Confluence Cloud](https://www.drawio.com/docs/tutorials/install-insert-diagram-confluence-cloud/) explains how to insert and display a diagram in a page.

## Optional OpenSpec installation

[OpenSpec](https://github.com/Fission-AI/OpenSpec) provides the planning commands. The [package manifest](../plugins/project-framework/skills/project-framework/assets/project/common/.project/tooling/package.json) pins OpenSpec and uses an [npm override](https://docs.npmjs.com/cli/v11/configuring-npm/package-json/#overrides) for the [Windows issue in cross-spawn](https://github.com/advisories/GHSA-ghv9-86vm-4v8m). The installer runs [npm ci](https://docs.npmjs.com/cli/v11/commands/npm-ci/) with lifecycle scripts disabled and the [committed lockfile](../plugins/project-framework/skills/project-framework/assets/project/common/.project/tooling/package-lock.json).
