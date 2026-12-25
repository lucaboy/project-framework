# Set up remote integrations

Read the project's `.project/INTEGRATIONS.md` before the first remote operation. It covers access checks, connector formats and page updates.

## Agree on each resource

| Resource | Needed | Read back |
| --- | --- | --- |
| GitHub repository | Owner, name, visibility | Exact repository, main branch, permissions shown |
| Bitbucket repository | Workspace, project, name, visibility | Exact repository and permissions shown |
| GitLab repository | Instance, namespace, project | Exact project and permissions shown |
| Jira | Site, project, where new tasks go | Project, available fields and transitions |
| Confluence | Site, space, parent page | Page, and access of the intended readers where visible |
| Hub and map | Space, parent, titles | Both pages after creation or update |

For each one reuse an explicit choice (existing, new, later) or ask about all of them together. `suggested_names` in the generator output are proposals. A new resource needs a confirmed destination and visibility. Propose private. Look for existing resources and name collisions first, create only within scope, read back and save the returned address with `project.py link`. Review the preview and add `--apply` to save. If creation needs admin rights, report that instead of choosing another destination.

## Protect the main branch

Check the actual default branch, the CI job that runs `trace`, and the repository's `tracking.mode`. In `report` mode missing reasons do not fail the job. Inspect who can push directly or bypass the rules. Where access is limited, report which settings remain unknown.

| Host | What to check |
| --- | --- |
| [GitHub](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) | Require pull requests and the job that runs the check (`checks` in the template). Review rulesets, classic protection and administrator bypass. |
| [GitLab](https://docs.gitlab.com/user/project/repository/branches/protected/) | Set *Allowed to push and merge* to *No one*, allow the intended reviewers to merge and require [successful pipelines](https://docs.gitlab.com/user/project/merge_requests/auto_merge/). |
| [Bitbucket Cloud](https://support.atlassian.com/bitbucket-cloud/docs/suggest-or-require-checks-before-a-merge/) | Restrict direct pushes and require successful builds. Confirm that unresolved checks actually block merges. Without Premium they only warn. |

Show the proposed settings and get approval before changing them. Check the result on the host.

## Hub and map

The hub is a short page written by a person. `project.py hub --text` drafts the **Project map** child in Markdown. It links to the repository, tracker and published documents. Preserve its JSON block for agents. The command never publishes the page. Create the hub only when it is absent and authorized. With an existing hub add only the child and ask its owner to link it. Prefer an ordinary page over a live document.

Technical contracts and diagrams stay with the code and Confluence shows a readable copy. Product or business pages can be the original themselves. Record which one it is in the index, and avoid two editable copies.

## When access does not work

- **If only the GitHub connector returns 404**, check the connector's GitHub App installation and its selected repositories. An installation on a personal account does not cover an organization.
- **If an Atlassian site is missing**, compare the exact site with the connector's authorized resources. Try the page through an already signed-in browser first and name that route in the task. Before reconnecting, check whether the client keeps several sites or replaces the current one, and ask which to keep.
- **If a tool is absent**, search the client's deferred tools before calling a service unavailable.

Ask only for the access needed, then repeat the exact read. A successful login does not prove that the grant changed, and a successful read does not prove write permission.

## Cost and environment

AI subscriptions, model APIs, CI minutes, Atlassian automation and Rovo have separate budgets. Check the current plan before adding frequent or paid work. In a cloud session, check which operations the provider and current permissions allow. Where hooks do not run, read `AGENTS.md` and run `python3 scripts/project.py status --text` manually.

For diagrams edited in draw.io and shown in Confluence see [drawio.md](drawio.md).

## Additional links on the project map

In `.project/config.json`, set the optional top-level `map_links` array to keep additional boards and handoff documents when regenerating the map. Each entry has a one-line `title` and an HTTPS `url`. For a Jira board also set `project_key`. For example, `{"title":"Commercial board","url":"https://example.atlassian.net/jira/software/projects/ADS/boards/4","project_key":"ADS"}`. The generator includes these links in the draft and its JSON manifest. The configured primary tracker governs the default preflight. Before acting on an explicitly authorized secondary board, read its own project and task. Keep that evidence with the task. A passing primary-project preflight cannot attest the secondary board.
