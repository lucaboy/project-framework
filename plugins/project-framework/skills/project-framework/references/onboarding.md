# Document an existing codebase

Start with the questions the reader needs answered. Keep an existing documentation structure when it works. In a project without the framework, skip the `project.py` commands and use the project's own paths.

## Gather evidence

Inspect the agreed notes, documents, implementation, manifests, contracts and CI. Check relevant worktrees, branches, unpushed commits, pull requests, issues and TODOs. Leave their state unchanged. Use commit history and context to date a claim.

Record source paths, revisions and how to retrieve them from another computer. Identify unpushed work and missing evidence. Refer to private material at its authorized source or use an approved, redacted summary. Keep secrets, personal contacts, contracts and financial details out of drafts and public repositories.

Use the confirmed `content_language`. If unset, suggest the user's language and ask once before drafting tracker or Confluence content.

## Propose a documentation tree

Start with one page explaining the project, how the parts fit, how to run it and how to check it. Split out a component when its explanation no longer fits. For a single correction, stay on the requested page. Use the [page templates](pages.md). Keep technical sources with code. Product or business pages may be authoritative in Confluence.

For broad onboarding, agree on the tree and coverage before extensive drafting. Reuse an explicit page request. Track each relevant area or component in a table and record gaps and proposed exclusions for review.

| Area | Reader question | Source | Target page | Evidence or gap | Reason for exclusion |
| --- | --- | --- | --- | --- | --- |

## Draft from actual files

For temporary drafts use `.project/local/onboarding/` after confirming Git ignores it. Commit durable technical sources in the appropriate repository so the next checkout can retrieve them.

Describe the behavior seen in the implementation, integrations, checks, release steps and surprising constraints. Cite sources for decisions. Write “reason not recorded” when the evidence runs out. Keep observations, proposals and open questions distinct.

Check related repositories before declaring an integration or operational dependency unknown. Separate a configured job from proof that it runs in production, and a historical rollout sequence from a rule for future changes.

For diagrams, keep the editable source and text explanation. Confirm rendering support, or plan a rendered image fallback. Do not call a code block a visible diagram. Read the [diagram rules](pages.md#diagrams) and [drawio.md](drawio.md) for publishing them in Confluence.

## Completeness review

Use the [quality gate](pages.md#documentation-quality-gate) before describing onboarding as complete. Reconcile every coverage-table row with the actual page and its evidence. A page title, component inventory or source link alone does not explain behavior. Unresolved gaps must be reported as partial coverage, with the missing source or decision identified.

Check the README, index, map and ticket links against the resulting project. Remove resolved questions and drafting placeholders. Follow links to guides, components and parent issues.

For an operational guide, follow its instructions from the stated prerequisites to the expected result where execution is permitted. For an explanation, check that an unfamiliar reader can identify responsibility, interactions and constraints without reconstructing the entire codebase. Request independent review when available and state whether it took place. Word counts and page hierarchy do not prove technical accuracy or usability.

## Review and publish

Present concrete drafts, evidence gaps and destination pages for user review before creating or updating remote content. Remove temporary drafting markers from approved text while retaining unresolved uncertainties as explicit open questions. Do not infer publishing permission from the earlier local adoption request.

Add each document to `docs/INDEX.md`. Register a technical source after committing the files it describes. Preview the entry, then repeat with `--apply`. Repeat `--covers` for all relevant paths.

```sh
python3 scripts/project.py doc --id api --type api --title "API" \
  --source docs/api.md --covers src/api --reviewed
```

Publish approved pages in the agreed tree and language. Read them back and inspect diagrams in a browser where possible. After confirming publication of this source, record it with `project.py doc --id api --page-url URL --published --apply`. For a page that is itself the original, use a new ID with `--type other --title TITLE --page-url URL --apply` and omit `--source` and `--published`. Python cannot verify remote content. Refresh the [project map](integrations.md#hub-and-map) while preserving the human hub.

## Turn unfinished work into a backlog

Separate ready-to-act work from items requiring clarification. Look for equivalent issues and link supporting evidence. Confirm which notes are still actionable. Present proposed issues with scope and acceptance criteria for selection. Create approved epics first, then child issues using returned keys and supported parent relationships. Read back actual links. Replace drafting placeholders such as “epic to create” in owned generated content after the real keys exist.

Do not infer assignments, issue transitions, completion or permission to push old branches from a list of notes. Follow `.project/WORKFLOW.md` for claims and subsequent execution.

## Handoff

Report created/updated pages and issues, source locations, reviewed versus unverified claims, open questions, excluded sensitive/stale material, and any unpushed work. A connector write or a rendered page is not evidence that described software passes its checks.
