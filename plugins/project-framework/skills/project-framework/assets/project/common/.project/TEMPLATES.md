# Content templates

Write in the confirmed content language for someone new to the project. Lead with the answer and link to details. Treat word counts as targets. Omit fields without content.

## Task issue (up to 120 words)

```text
Title: action and result, preferably under 70 characters
Outcome: what must be true at completion.
Scope: affected repository or area and relevant exclusions.
Done when: observable acceptance criteria.
Where to look: known files or paths.
References: links to the initiative, plan, page or contract.
```

## Initiative or epic (up to 80 words)

```text
Title: user or business outcome
Expected result: one sentence.
Success measure: how to observe the result.
Plan: link to the agreed plan or specification.
```

## Decision record (up to 200 words)

Save each accepted decision in `docs/decisions/YYYY-MM-DD-short-title.md`.

```text
# <The decision in one sentence>

Decided by: <person>
Source: <issue, pull request or meeting>

Context: what required a choice.
Decision: what we will do.
Why: the reason and why each alternative was rejected.
Enforced by: <command or check>, or "not enforced".
Revisit when: <observable condition>.
```

Ask the decision maker to confirm the reason. If unknown, write "reason not recorded". When a decision changes, move the older record to `docs/decisions/replaced/` and link to its replacement at the top. Update links in the documentation index.

## Milestone comments

Use one short comment per milestone. Report the checks that ran and any gaps.

```text
Started: branch <name>, plan <link if any>.
In review: <pull request link or branch awaiting push>, <checks and results> on <revision>.
Blocked: need <what> from <whom>.
Closed: <what changed>, <updated documents or none>.
```
