# External references

These references document the clients and services used by the package. They do not establish access to a particular account or prove that an integration has been tested. Use the schemas and permissions exposed by the current client; see [VALIDATION.md](../VALIDATION.md) for observed results and remaining gaps.

## Agent clients

| Documentation | Used for |
| --- | --- |
| [OpenAI: AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md) | Repository instructions and override precedence |
| [OpenAI: skills](https://learn.chatgpt.com/docs/build-skills) | Skill discovery, supporting resources and UI metadata |
| [OpenAI: hooks](https://learn.chatgpt.com/docs/hooks) | Session hooks and execution support |
| [Claude Code: memory](https://code.claude.com/docs/en/memory) | Importing shared instructions through CLAUDE.md |
| [Claude Code: skills](https://code.claude.com/docs/en/skills) | Skill discovery and resources |
| [Claude Code: hooks](https://code.claude.com/docs/en/hooks) | Hook configuration and execution |
| [Claude Code: MCP](https://code.claude.com/docs/en/mcp) | Client connections and authentication |

Hook configuration is not proof of activation. Check support and trust in the actual environment; the bundled shell commands require a compatible shell.

## Repository and documentation services

| Documentation | Used for |
| --- | --- |
| [GitLab CI rules](https://docs.gitlab.com/ci/jobs/job_rules/) | Merge request and default-branch checks |
| [Atlassian OAuth resources](https://developer.atlassian.com/cloud/confluence/oauth-2-3lo-apps/) | Sites covered by the current grant and limits of site discovery |
| [Git worktrees](https://git-scm.com/docs/git-worktree) | Linked worktrees and shared repository identity |
| [GitHub repository API](https://docs.github.com/en/rest/repos/repos#get-a-repository) | Reading the exact repository and reported permissions |
| [GitHub CLI authentication](https://cli.github.com/manual/gh_auth_status) | Checking CLI authentication |
| [Bitbucket Pipelines](https://support.atlassian.com/bitbucket-cloud/docs/configure-bitbucket-pipelinesyml/) | Provider-specific CI configuration |
| [Atlassian MCP tools](https://developer.atlassian.com/cloud/rovo-mcp/guides/supported-tools/) | Runtime tool discovery and operation capabilities |
| [Atlassian MCP setup](https://developer.atlassian.com/cloud/rovo-mcp/guides/getting-started/) | Connection and authorization |
| [draw.io for Confluence](https://www.drawio.com/docs/tutorials/install-insert-diagram-confluence-cloud/) | The destination's diagram app and rendering |

Remote publication is an agent/client operation, not a Python helper capability. A successful read does not prove write permission. Confluence formats, app extensions and attachment behavior must be checked at the destination; no bidirectional document or diagram synchronization is provided.

## Workflow review

[Git status porcelain](https://git-scm.com/docs/git-status) and [Git worktree output](https://git-scm.com/docs/git-worktree) define the local observations used in checkout comparisons. Local tracking refs can be stale. [Git merge](https://git-scm.com/docs/git-merge) documents fast-forward and ignored-file behavior.

The [OpenAI Agents SDK review workflow](https://github.com/openai/openai-agents-python/blob/main/.agents/skills/implementation-final-review/SKILL.md) illustrates matching review depth to impact and checking the final diff. A [Reddit discussion of handoffs](https://www.reddit.com/r/AI_Agents/comments/1y0tdak/i_run_several_coding_agents_in_parallel_on_one/) and [Ravin Perera's worktree exercise on Medium](https://ravin-perera.medium.com/building-a-multi-agent-coding-workspace-with-forge-2bbe2b2ea93d) supplied examples of missing context, shared resources and coordination costs. These practitioner accounts inform test scenarios. The package does not require their tooling, schedules or team structure.

## Optional planning integration

[OpenSpec](https://github.com/Fission-AI/OpenSpec) is an optional local dependency, pinned to [2.0.0](https://www.npmjs.com/package/@fission-ai/openspec/v/2.0.0). Its package and transitive dependencies are recorded in `assets/project/common/.project/tooling/package-lock.json`. Setup uses [npm ci](https://docs.npmjs.com/cli/v11/commands/npm-ci) with lifecycle scripts disabled. No installed OpenSpec implementation is included in the release archive.

Reuse the project's existing planning format when it already meets the task's needs. Selecting this framework does not require another specification tool or a change to the authoritative tracker.

## Specialist skills and evaluation

The [Agent Skills specification](https://agentskills.io/specification) describes loading detail on demand. The [evaluation guide](https://agentskills.io/skill-creation/evaluating-skills) describes testing realistic requests with observable outcomes. For a proposed dependency, inspect the publisher, revision and complete skill contents, including scripts and external access. [Anthropic security considerations](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview#security-considerations)

The [WordPress project's skill repository](https://github.com/WordPress/agent-skills) illustrates a maintainer source with task-specific options for plugins, themes and REST endpoints. Evaluate a particular skill at a specific revision when a project needs it.
