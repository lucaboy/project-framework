# Integrations and access checks

The generator creates no remote resources. `python3 scripts/project.py integrations` lists saved links. An empty URL is pending. A saved URL identifies the destination, but access still needs checking.

## Before the first remote operation

1. Check available tools, including those loaded on demand. Match the repository, Jira site and project key, or Confluence site and space to `.project/config.json`.
2. Read the exact target through the route you will use. An empty search result proves little. If access fails, name the service and target, ask for the missing access and continue independent work. Never copy credentials between clients or computers.
3. Check authorization separately for writes. Read back each change and record the actual resource URL where appropriate.

## Check a session

`python3 scripts/project.py preflight` lists local tools and configured services. Add `--live` for read-only GitHub CLI checks of selected github.com repositories. Without a selection it checks all configured GitHub repositories on that host.

For Jira, run `python3 scripts/project.py preflight --session ID --require jira` with this chat's session ID. Exit 2 means the check is blocked or could not run. After reading the project, record the result with the exact `target` object from the report and short references free of credentials or raw output.

`python3 scripts/preflight.py record --session ID --service jira --status verified_read --target 'JSON TARGET FROM THE REPORT' --identity ACCOUNT --tool TOOL --evidence "WHAT WAS READ"`

Repeat the required check. Evidence expires after ten minutes. Use `--require repository` or `--require confluence` for other services. For a workspace component use `--require-repo NAME` and record with `--service repository --repo NAME`. If a route matters, pass the same `--via` value to both commands.

## Save project links

Preview the links you have confirmed, then add `--apply` to save them.

```sh
python3 scripts/project.py link --repository-url https://github.com/ORG/REPOSITORY \
  --jira-url https://SITE.atlassian.net --jira-project-key APP
```

Use HTTPS links without credentials, queries, fragments or custom ports. Keep tokens, cookies and passwords in the client's secret store.

## Confluence and the tracker

The repository holds execution instructions and technical specifications. Use the configured tracker for ownership and task status. Match the [workflow](WORKFLOW.md) to the transitions the site supports. Respect the project's automation settings and the user's authorization.

The human-written hub introduces the project. Its **Project map** child links to the repository, tracker and published documents. Generate the draft with `python3 scripts/project.py hub --text`. Translate the prose into the confirmed language and preserve the JSON manifest. Save the returned addresses with `python3 scripts/project.py link --hub-url URL --map-url URL --apply`.

Preserve human-written pages, diagrams and descriptions. Read the current page and version, then edit only the relevant section. Replace an entire page only if it is wholly generated. Business or product pages can be the original source.

Check the connector's format guide before editing. HTML and Confluence storage XML differ. If a draft snapshot is required, retrieve the full draft in the intended format and pass its snapshot token. On conflict read it again. Respect space instructions and distinguish a saved draft from a published page.
