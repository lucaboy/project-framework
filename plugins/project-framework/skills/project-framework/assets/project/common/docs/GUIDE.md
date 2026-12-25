# Working together on this project

Start with the task and the outcome you need. The tracker and repository hold the information someone will need to continue in another chat, on another computer or with a different tool.

| Question | Where to look |
| --- | --- |
| What are we doing and why? | The issue and its linked plan |
| Where did this task stop? | The checkpoint in `docs/tasks/` on the task branch |
| Why did we choose this approach? | Decision records in `docs/decisions/` |
| What changed? | Git history and the linked task, pull request or explanation |
| What instructions does the agent follow? | `AGENTS.md` and the [working protocol](../.project/WORKFLOW.md) |

## See the current state

Run these commands from the project root with Python 3.10 or later.

- `python3 scripts/project.py status --text` summarizes the checkout, recent checks and open work. It reads branches known to this clone. Run `git fetch` first to refresh remote branches.
- `python3 scripts/project.py report` prints a Markdown report with work in progress, recent changes and decisions. Add `--output .project/local/report.md` to save a local copy. Running it again replaces that file.
- `python3 scripts/project.py doctor` lists missing files, setup gaps and documents that may need review. Read the warnings even when the command succeeds.

## Ask an agent for work

Describe what should change, what is out of scope and how you will recognize success. For larger tasks ask for a plan and review it first. You decide on accounts, destinations, permissions, merges, installations and the language of tasks and documents.

Use a separate chat for a parallel task or independent review. Before changing computer or tool, ask the agent to commit the work, refresh the checkpoint, then commit and push it with the branch. Confirm the remote has both commits.

## Understand the checks

| Evidence | What it tells you |
| --- | --- |
| Git history | The committed changes, dates and recorded author and committer identities |
| `project.py verify` | Which configured checks ran against which local sources. Check for skipped or unconfigured repositories. |
| `project.py trace` | Changes missing an accepted reason and unfinished task records removed without explanation. A recognized pull request can count even with an empty description. |
| CI and branch rules | In `report` mode missing reasons are warnings. In `required` mode they fail the check. To block merges, require the check on the Git host and restrict direct pushes and bypasses. |

Read the reason yourself. The check cannot judge its accuracy. Review changes to CI, `scripts/` and `.project/config.json` because they can alter the checks. Instructions and startup messages are reminders an agent can miss.

CI sees only the commits it receives. Workspace CI covers the coordination repository. Each component needs its own checks. Changes made directly in a database, hosting console, Jira or Confluence need separate verification.

## Optional specialist skills

An agent may suggest a skill when a task exposes a gap or you ask for one. It should explain the benefit, source, access and alternative without it. Consider one at a time.

Prefer the technology's maintainers. Inspect the instructions and scripts, and pin a version or commit. Popularity and automated labels cannot establish safety. Keep private details out of catalog searches. Installation is your choice and work can continue without it.
