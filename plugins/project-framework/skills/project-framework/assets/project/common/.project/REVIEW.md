# Review criteria

For changes to behavior, contracts, releases or shared state, ask someone who did not write the change to review it. Provide the request, acceptance criteria, base and tested revisions, complete diff and check results. Include new files and local edits. Leave conclusions open. If independent review is unavailable, state the limits of your own review.

## Review without editing

1. Match each acceptance criterion to the implementation and a check that would fail without the change.
2. Check callers, API contracts, migrations and configuration for regressions.
3. Consider missing or invalid input, insufficient permissions and concurrent updates.
4. Look for secrets or unintended personal data in code, logs and checkpoints. Report locations without repeating sensitive values.
5. Check that the task or stated reason fits the diff and affected documents still describe the behavior.
6. Inspect changes to CI, `scripts/` and `.project/config.json` for weaker checks.

## Report the result

Lead with concrete risks in order of impact. Give the file, line, consequence and evidence for each. State the scope reviewed, any uncertainty and whether you found issues. Omit unrelated style changes.

After fixes or a base change, compare the final diff with the reviewed version. Repeat affected checks and summarize the result and its limits in the pull request.
