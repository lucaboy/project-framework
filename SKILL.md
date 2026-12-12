---
name: project-framework
description: Set up or improve how AI agents work on a project, adopt an existing repository, coordinate parallel work across repositories, or resume a task from its recorded state. Use for workflow reviews, onboarding, upgrades and handoffs.
license: MIT
---

# Project methodology

Start from the user's outcome and the evidence that would establish it. Reuse the project's instructions, decisions, tracker, checks and existing authorization. Explain decisions in the user's language. Resolve `<skill>` to this package's directory. The scripts use Python 3.10+ (`python3`, `python` or `py -3`).

## Choose the entry point

| Request | First action |
| --- | --- |
| Question, investigation or one-off advice | Answer from the relevant sources. Avoid creating tasks, checkpoints or permanent tooling for an answer. |
| Review how agents work | Sample real tasks across the requested projects. Compare instructions in force at the time with actions, revisions, checks and delivery evidence. Distinguish observed facts from agent reports. Reproduce recurring failures in disposable fixtures before changing defaults. |
| Resume a task or open a project link | Follow [resume.md](references/resume.md). Identify the task owner, active branch, recorded commits and next action before editing. |
| Sibling clones, multiple worktrees or parallel delivery | Follow [workspace.md](references/workspace.md) to locate the coordination repository, isolate changes and verify the combined result. |
| Adopt a repository or start a project | Follow the setup below. An existing `.project/template-state.json` identifies an adopted checkout. |
| Upgrade an adopted project | Follow [procedure.md](references/procedure.md#language-during-updates). Preview against the intended integration branch and preserve local adaptations. |
| Interrupted generator operation | Preview `framework.py recover <directory>`, then use `--apply` to complete the journaled operation. |

For a resume, rollout or ambiguous checkout, run `python3 <skill>/scripts/framework.py inspect <directory>` with `--target origin/BRANCH` and `--task ID` when known. It works on old installations and sibling clones without fetching. Compare the package, working files, HEAD and target. A tracking branch may differ from the integration branch. Preserve local changes and reconcile conflicting evidence before acting on it. Check the project's actual CLI before relying on newer options.

## Match the checks to the work

Follow the active checkout's `AGENTS.md` and `.project/WORKFLOW.md`. Scope access checks to the resources needed. For a content edit or prototype inspect the resulting artifact. For code, including UI implementation, run the affected software checks and verify the requested behavior. For parallel changes give each writer a bounded scope, name the integrator and check shared contracts after combining changes. Report the tested revision, gaps and observed delivery stage. A missing dependency blocks only the work that needs it.

## Set up the workflow

1. **Inspect the project.** Read local instructions, Git roots, automation and the commands people run. Choose single, workspace or component from the layout. Ask only about decisions that affect setup. Optional services can be deferred.
2. **Confirm shared content language.** Reuse an explicit choice or saved nonempty `content_language`. Otherwise ask once whether tickets, comments and documentation should use the conversation language, English or another language. Group this with other missing setup choices. Preserve existing authored content.
3. **Preview changes.**

   ```sh
   python3 <skill>/scripts/framework.py init <directory> --name "Project name" \
     --provider <selected-provider> --tracker <selected-tracker> --profile generic
   ```

   Use explicit choices. The bundled Git adapters support GitHub with GitHub Issues or Jira, and Bitbucket or GitLab with Jira. For other tools retain existing conventions and identify operations needing an adapter. Use `--adopt` for existing content and `--kind workspace` for a coordination repository. Resolve conflicts on an adoption branch. Add `--apply` within scope and `--git` only for Git initialization. See [procedure.md](references/procedure.md) for adoption, optional OpenSpec, update and recovery.
4. **Configure checks.** Set purpose and verification commands in `.project/config.json`, per repository in a workspace. Save the choice with `python3 scripts/project.py language --set "<language>" --apply`. Review the adoption inventory against actual files and commands before marking it reviewed. Preserve CI and the current planning format.
5. **Connect services in scope.** Follow [integrations.md](references/integrations.md). Establish destination and visibility before creation. For multiple sites use the authorized route for the specific site and operation. Translate `project.py hub` draft prose to the confirmed language, preserve identifiers and JSON, and update only the generated part of a mixed page.
6. **Keep optional choices small.** During setup or adoption ask once about a secrets workflow and reuse the answer on resume. Follow [secrets.md](references/secrets.md) if selected. For concrete gaps use the [specialist suggestion criteria](assets/project/common/docs/GUIDE.md#optional-specialist-skills). Installation is a separate choice. Offer [content onboarding](references/onboarding.md) for existing knowledge.
7. **Verify and hand off.** Run `doctor`, applicable preflight and project checks. Report version, changes, results, unresolved dependencies and any next action. Distinguish structure, application checks, remote access and delivery. See [sources.md](references/sources.md) and [VALIDATION.md](VALIDATION.md).

The generator previews by default. Local checks write ignored reports. `repos --update` fetches and fast-forwards eligible checkouts. `spec` executes the requested OpenSpec command. Real service operations use the user's authorized client.
