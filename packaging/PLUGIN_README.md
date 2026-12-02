# Project Framework

Set up a repeatable workflow for a Git repository. The included skill helps you scope work, record ownership and decisions, verify outcomes, and resume work in another session. Use it on an empty directory or adopt it in an existing repository.

## Start a project

In Codex, select the Project Framework skill under the installed plugin. Its qualified name is `project-framework:project-framework`. In Claude Code, use `/project-framework:project-framework`. Try this prompt.

> Preview an adoption plan for this repository with Project Framework. Reuse its current tools and conventions. Leave files unchanged until I request that you apply the plan.

The plugin includes the Python scripts and templates. Local setup requires Python 3.10 or newer and Git. The generator previews changes by default. It writes project files when invoked with `--apply`. Generated project hooks depend on the client's project trust settings and can also be run manually through the generated project CLI.

GitHub Issues and Jira are supported task trackers for the documented Git provider combinations. Confluence and OpenSpec are optional. Service integrations use the access already available to the client. OpenSpec requires Node.js and npm when selected. See the [source repository](https://github.com/lucaboy/project-framework) for the supported configurations and validation details.

Licensed under [MIT](LICENSE).
