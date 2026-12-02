---
name: project-framework
description: Set up or improve how an AI agent works on a project, adopt an existing repository, coordinate work across repositories, or resume a task from its recorded state. Use for project methodology, onboarding, workflow updates and handoffs.
license: MIT
---

# Project methodology

Start with the outcome in the user's own words. Find the source that can answer the question, identify the smallest useful change and decide how to tell whether it worked. Use the project's existing tracker, instructions and checks. Explain decisions in the user's language. A contributor can describe the result they need in ordinary language and leave the commands to the agent.

## Choose the entry point

| Request or starting point | First action |
| --- | --- |
| Advice, investigation or a one-off task | Apply the method directly. Return the answer and its evidence. Set up persistent project tooling only when requested. |
| Resume from a checkout, repository URL or Confluence hub | Read [resume.md](references/resume.md). Find the task, branch and next action before changing files. |
| Directory containing several clones or worktrees | Inspect their project instructions for the coordination repository. Follow [workspace.md](references/workspace.md) before choosing a root. |
| Adopt a repository or start a project | Follow the setup below. An existing `.project/template-state.json` identifies an adopted checkout. |
| Upgrade an adopted project | Follow [procedure.md](references/procedure.md#language-during-updates). Preview against the intended integration branch and preserve local adaptations. |
| Interrupted generator operation | Preview `framework.py recover <directory>`, then use `--apply` to complete the journaled operation. |

For daily work in an adopted project, use its `AGENTS.md` and `.project/WORKFLOW.md`. A question can end with an answer. For a change, identify the owner and acceptance check. For work across systems, also establish the relevant repositories, order of delivery and observable result in the target environment. Reuse decisions and authorization already supplied.

## Set up the workflow

1. **Inspect the project.** Read local instructions, Git roots, existing automation and the commands people actually run. Use the repository layout to choose single, workspace or component. The generic profile assumes no stack. Ask only about choices that affect this setup, in plain language. Optional services can be deferred.
2. **Confirm the language of shared content.** Reuse an explicit choice or a saved nonempty `content_language`. Otherwise ask once whether tickets, comments and documentation should use the conversation language, English or another language. Group this with any other missing setup choices. Preserve existing authored content.
3. **Preview the local changes.** Use Python 3.10+ (`python3`, `python` or `py -3` as appropriate). Resolve `<skill>` to this package's directory.

   ```sh
   python3 <skill>/scripts/framework.py init <directory> --name "Project name" \
     --provider <selected-provider> --tracker <selected-tracker> --profile generic
   ```

   Use explicit provider/tracker choices. The bundled Git adapters support GitHub with GitHub Issues or Jira, and Bitbucket or GitLab with Jira. For other tools, retain the project's conventions and identify which operations need an adapter. Use `--adopt` for existing content and `--kind workspace` for a coordination repository. Inspect the preview and resolve conflicts on an adoption branch. Add `--apply` within the authorized scope and `--git` only when Git initialization is needed. See [procedure.md](references/procedure.md) for adoption, update and recovery details.
4. **Configure real checks.** Set the purpose and verification commands in `.project/config.json`, per repository in a workspace. Save the confirmed content language with `python3 scripts/project.py language --set "<language>" --apply`. Review the adoption inventory against actual files and commands before marking it reviewed. Preserve existing CI. Reuse the current planning format. When OpenSpec is selected, follow [procedure.md](references/procedure.md) for the pinned installation and check.
5. **Connect only the services in scope.** Follow [integrations.md](references/integrations.md) for existing, new or deferred resources. Establish the exact destination and visibility before creation. For more than one Atlassian site, use the authorized route for the specific site and operation. Use the confirmed language before writing tickets or pages. `project.py hub` produces an English draft. Translate its prose, preserve its identifiers and JSON, and check which part of the destination page is generated.
6. **Keep optional choices small.** During setup or adoption ask once about a secrets workflow and reuse the answer on resume. Follow [secrets.md](references/secrets.md) if selected. When a concrete task or recurring gap merits a specialist skill, use the [suggestion criteria](assets/project/common/docs/GUIDE.md#optional-specialist-skills). A new dependency is a separate choice. For an existing project, offer [content onboarding](references/onboarding.md) when there is existing knowledge to organize.
7. **Verify and hand off.** Run `doctor`, the applicable session preflight and the project checks. Report what changed, the version, what passed, what remains unverified and the next action if work continues. Distinguish application behavior, remote access through each route and actual delivery. A local configuration or successful read establishes only what was observed.

The generator previews by default. Local checks write ignored reports. `repos --update` fetches and fast-forwards eligible checkouts and `spec` executes the requested OpenSpec command. Real service operations run through the user's authorized client. See [sources.md](references/sources.md) for primary documentation and [VALIDATION.md](VALIDATION.md) for verification scope.
