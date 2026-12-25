---
name: project-framework
description: "Set up or maintain the shared workflow of a Git project so that context, reasons for changes and readable documentation stay in the repository across chats, computers and AI agents. Use to start a project, adopt an existing repository, document an existing codebase, coordinate several repositories or worktrees, review how agents work, or update an installed Project Framework. Not for implementing a single feature or upgrading dependencies."
license: MIT
compatibility: Requires Git and Python 3.10 or newer.
---

# Project Framework

The project should be understandable and resumable by someone who has only the repository and the tracker. Aim for all three outcomes.

1. Context that does not depend on one chat, computer or AI provider.
2. Every landed change traceable to a reason, with gaps visible.
3. Documentation a person can read without knowing this tool.

Prefer what the project already has. Add the smallest thing that closes a real gap. Explain choices in the user's language.

Replace `<skill>` with this directory and `<directory>` with the project root. Use `python3`, `python` or `py -3`. The generator previews changes by default. Run `python3 scripts/project.py` commands from the generated project root.

## Choose the entry point

| Request | Go to |
| --- | --- |
| Question or one-off advice | Answer from the sources. Create no tasks, checkpoints or tooling. |
| Start a project or adopt a repository | Setup below, with [adopt.md](references/adopt.md) for existing content |
| Resume or hand off a task | The `resume-project-task` skill ([instructions](../resume-project-task/SKILL.md)) |
| Document an existing codebase, organize notes or a backlog | [onboarding.md](references/onboarding.md) |
| Several repositories or sibling clones | [workspace.md](references/workspace.md) |
| Review how agents work on a project | [review.md](references/review.md) |
| Update an installed version, or recover an interrupted run | [update.md](references/update.md) |
| Meaning of a verification or tracking result | [verification.md](references/verification.md) |

Inspect unfamiliar Git checkouts without fetching. By default the comparison uses the tracked upstream. Add `--target origin/main` only if that local ref is the intended target.

```sh
python3 <skill>/scripts/framework.py inspect <directory>
```

If `.project/template-state.json` exists, check the installed version before choosing [update](references/update.md). If `.project/local/framework-pending.json` exists, [recover the interrupted run](references/update.md#recover-an-interrupted-run) first.

## Set up a project

1. **Look first.** Read the instructions, documents, CI and commands people really use. Note the Git host, tracker, main branch and whether it is one repository or several.
2. **Confirm missing choices together.** Ask only about unresolved choices that affect setup, such as the tracker, writing language and new remote destinations. Defer optional services.
3. **Preview the setup.** This example uses GitHub Issues.

   ```sh
   python3 <skill>/scripts/framework.py init <directory> --name "Project name" \
     --provider github --tracker github
   ```

   The defaults are `--provider github --tracker jira`. Bitbucket and GitLab support Jira. Add `--adopt` for existing content, `--kind workspace` for a coordination repository and `--git` to initialize Git. Review warnings, especially ignored files. When local edits are in scope, repeat with `--apply`. For components follow [workspace setup](references/workspace.md#setup) instead of the steps below.
4. **Fill in only facts.** Save the confirmed language with `project.py language --set LANGUAGE --apply`. Set `purpose` and the real check `commands` in `.project/config.json` (per component in workspaces). Complete the README and check `docs/INDEX.md`. Mark unknowns as open questions. Do not create documents for topics nobody asked about, and do not invent past reasons.
5. **Record project rules.** Name any commands that check dependencies and secrets. Pair each architecture rule with its check or mark it "not enforced". Keep rules in `AGENTS.md` outside the managed section and lasting choices in `docs/decisions/`. Omit general advice.
6. **Make tracking real.** Commit the setup alone, then run `project.py trace --text`. New projects use `required` tracking by default. Adopted projects use `report`. Check that CI runs `trace` and the host requires that check on the default branch. Report any gaps or settings you could not inspect. Propose changes before altering branch protection.
7. **Connect services in scope** with [integrations.md](references/integrations.md). Offer a [secrets workflow](references/secrets.md) once if the project handles credentials.
8. **Verify and report.** Run `doctor` and `status --text`. Review the configured commands before running `verify`, which executes them immediately. Report version, files changed, real results, what is not enforced and the next step.

A specialist skill or plugin is an optional suggestion for a concrete gap, never a setup step. Use the [selection criteria](assets/project/common/docs/GUIDE.md#optional-specialist-skills).
