# Review criteria

Use an independent reviewer for changes to behavior, contracts, releases or shared state. Give the reviewer the request, acceptance criteria, base and tested revisions, complete diff (including new files and local changes), and check results. Leave conclusions open. The reviewer reads without editing. If unavailable, identify the limits of self-review.

Check, in order:

1. Acceptance criteria are implemented and have meaningful verification.
2. Existing behavior remains intact: callers, API contracts, migrations and configuration.
3. New failure and edge cases: missing input, permissions and concurrency.
4. Secrets or personal data accidentally included in code or logs.
5. Required API, flow or infrastructure documentation changes.

Report the scope reviewed, concrete correctness risks with file, line and consequence, and remaining uncertainty. If none are found, say so. Avoid unrelated style changes. After fixes or a base change, compare the final diff with the reviewed content. Repeat affected checks and review any changed behavior or dependencies. Summarize the result and limits in the PR.
