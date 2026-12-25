# Documentation index

Add each new page to this table. Update links when pages move and remove rows for deleted pages. Link to documents in other systems, such as Confluence, instead of copying them.

| Document | What it answers |
| --- | --- |
| [Guide](GUIDE.md) | How do I work with an agent and check the result? |
| [Working protocol](../.project/WORKFLOW.md) | How do I start, verify, deliver or resume a task? |
| [Integrations](../.project/INTEGRATIONS.md) | How do I check access and update a project map? |
| [Review criteria](../.project/REVIEW.md) | What should an independent reviewer check? |
| [Templates](../.project/TEMPLATES.md) | How do I write an issue, a decision or a progress update? |

<!-- existing documents -->

## Where information lives

| Information | Source |
| --- | --- |
| Priorities, ownership and task status | The tracker linked in `.project/config.json` |
| State needed to resume a task | `docs/tasks/ID.json` on the task branch |
| Decisions and their reasons | `docs/decisions/YYYY-MM-DD-short-title.md`, with older decisions in `docs/decisions/replaced/` |
| Component behavior | A page next to its code or in `docs/`, listed above |
| What changed and why | Git history and the linked tasks, pull requests or explanations |
