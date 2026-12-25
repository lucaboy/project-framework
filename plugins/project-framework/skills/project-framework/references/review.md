# Review how agents work

Use when someone wants to know whether agents follow the project's workflow, or why work gets lost, repeated or merged without a reason. The result is a short, evidence-based list of gaps with the smallest fix for each.

## Collect evidence

Sample recent tasks across people, clients and sizes. Aim for five to ten, including one that went badly. For each task examine the available records.

- the issue and its comments, the branch and the merged change.
- `git log`, `project.py trace --text` and checkpoints in `docs/tasks/`, also on other branches.
- the instructions and template version in force then, using `git show COMMIT:AGENTS.md` and `git show COMMIT:.project/template-state.json`.
- CI results of the merged commit.

Agent reports are claims. Compare them with commits, checks and the running result.

## Compare

| Task | Expected by the instructions | What happened | Evidence | Effect |
| --- | --- | --- | --- | --- |

Separate observation, likely cause and what you could not establish. One missed rule cannot establish a pattern.

## Propose the smallest fix

Try these in order, stopping when the gap is closed.

1. Remove a rule nobody needs or that contradicts another.
2. Turn a rule that must hold into a command in `.project/config.json` or a required CI check.
3. Make one instruction concrete and put it where the work happens.
4. Add new text only if the earlier options cannot close the gap.

Project rules go in `AGENTS.md` outside the managed section. Report a defect of the framework itself to its maintainers instead of patching managed files.

## Report

Lead with the two or three gaps that cost the most, each with evidence, fix and how to see that it worked. State the sample and what you did not check. For a review-only request, leave files unchanged.
