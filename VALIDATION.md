# Release validation

Each entry records the checks run for that version and the limits of the results.

## Version 2.0.0 — release checks, 2026-12-26

All 404 tests passed on macOS arm64 with Python 3.14.6 and 3.15.3, run by module. The 13 additional tests since the previous local run use synthetic repositories and task data.

- A fresh clone of a project created with 1.3.0 found a numeric GitHub checkpoint on another branch under all three spellings of the issue. A handoff kept the original path and reported the active owner. Tests also cover configured Jira keys, untracked aliases and incomplete Git trees.
- With more than 60 branch refs, `status` and `report` found an older task. The session summary still limits its search and reports skipped branches.
- In required mode, an empty JSON file provided no reason for a change. A text file with the same summary as a removed task did not count as a replacement. A partial clone missing a required checkpoint blob reported an incomplete check.
- A generated GitLab job ran locally against a temporary Git remote. Detached requests used the current target settings. An unavailable target or a fork job outside the target project stopped the check. Temporary merges used their first parent.
- Both clients installed the plugin from a local marketplace into empty profiles. The installed skill files matched the repository, previews left empty destinations untouched and both generated projects passed `doctor`. The Claude Code marketplace and directory profile passed strict validation.

### Earlier local checks, 2026-12-25

The local checks ran on macOS arm64 with Git 2.54.0. The optional OpenSpec check downloaded npm packages into a temporary project. These checks did not publish anything.

| Check | Result |
| --- | --- |
| Python | All 391 tests passed on Python 3.14.6 and 3.15.3, run by module. All Python files parsed with the Python 3.10 grammar. |
| Randomized Git histories | Across 80 simulated teams merging and pushing by hand, some with an upstream repository, `trace` flagged all 112 changes without a recorded reason and no others. |
| Claude Code 2.1.358 | The plugin and marketplace passed strict validation, including the directory profile. |
| Marketplace installation in an empty Claude Code profile | The client found both skills and estimated about 210 extra tokens per session after the documentation review. |
| Local marketplace in an empty Codex CLI 0.180.0-alpha.5.1 profile | The client installed and enabled plugin 2.0.0 with both skills. |
| Upgrade from 1.3.0 | Six generated projects covered all three project types with and without adoption. A second preview proposed no changes. Upgrading copied skills preserved local edits in backups for both clients. |
| Optional OpenSpec 2.0.0 with Node 24.22.2 and npm 11.19.1 | `npm ci` installed the `cross-spawn` 7.1.2 override. `openspec --apply`, `doctor` and `spec list --json` passed. Both clients received the six expected skills. |
| Claude Code and Codex ZIP packages | A project generated from each extracted archive passed `doctor` and `verify` with a configured sample check. |
| [Evaluation fixtures](plugins/project-framework/evals/) | The setup scripts ran in empty directories. The model evaluations require a signed-in client and were skipped. |

### Independent review

Reviewers checked change tracking, file preservation, shared state and instructions. A second agent reproduced each finding before it was accepted.

| Round | Confirmed | Serious | Outcome |
| --- | --- | --- | --- |
| Full version | 45 | 3 | Fixed or narrowed to a documented limitation |
| Review of first-round fixes | 11 | 0 | Fixed |
| Review of second-round fixes | 10 | 1 | Nine fixed, one documented limitation |

The first round found three serious issues. A `git pull` merge on the main branch hid previously reported changes, commits in a detached checkout went unreported and a merge hid the task's next step. A second-round fix introduced a fourth issue. The tool could mistake a merge of the project's own main branch for an explained upstream merge and hide other contributors' changes. New tests and the randomized histories covered the third-round fixes.

Seven additional regression tests passed after integration fixes. They cover recovery cleanup, ignore rules, concurrent saves, older task IDs, duplicate records, damaged Git revisions and stale local records when the list of tasks on other branches fills up.

### Hosted CI

The [Ubuntu checks before the fixture fix](https://github.com/lucaboy/project-framework/actions/runs/51854976878) failed on Python 3.10 and 3.14. Two tests pushed to `main` in a temporary Git repository whose default branch was `master`, so fresh clones had no checked-out files. The fixture now initializes that repository on `main`. Both tests passed locally with Git configured to default to either `master` or `trunk`.

The [Intel macOS job](https://github.com/lucaboy/project-framework/actions/runs/51854871721/job/160316024790) reported the same two failures and reached its ten-minute limit before finishing the suite. Its time limit is now twenty minutes. The test selection is unchanged.

Check the [workflow runs on main](https://github.com/lucaboy/project-framework/actions/workflows/validate.yml?query=branch%3Amain) for the result on a particular revision. These jobs exercise the framework and its generated projects on GitHub-hosted runners. Deploying a generated pipeline to a Git host requires separate validation.

### Comparison with 1.3.0

Eight agents started from fresh clones of the same small project set up with either version. Neither the agents nor the evaluator knew which version they were assessing.

| Scenario | 1.3.0 | 2.0.0 |
| --- | --- | --- |
| Resume a task with a newer record on another branch (two runs each) | Both agents found the right step by listing branches manually. Neither committed. One left the record unchanged. | Both found the right step, committed and updated the record. |
| Fix a typo (one run each) | Fixed but uncommitted. The agent invented a local task ID and asked for an issue number. | Fixed and committed with a reason. |
| Find five answers as a non-programmer (one run each) | None found. | Three complete answers, one partial and one missing. |

These few runs used one model. Small differences could be due to chance. Both agents noticed the outdated next step that 1.3.0 reported.

After the initial fixes and before the last two review rounds, three more agents tried 2.0.0. One resumed on the right branch, avoided the rejected approach and committed the code and checkpoint. One open question remained only in chat. Another fixed the typo and recorded the reason without creating a checkpoint. The third found all five answers, although most changes cited only an issue number as the reason.

### Outside the local checks

- Windows, Linux and execution on Python 3.10 through 3.13.
- Hosted runs of the generated GitHub, GitLab and Bitbucket pipelines. The steps ran locally with simulated variables. Merge queues, merge trains and pull requests from forks remain untested.
- Interactive Claude Code and Codex sessions, including trust and execution of session hooks.
- Writes from generated projects to GitHub, Jira or Confluence.
- Production rollout. The repeatable upgrade tests use generated projects with local edits from versions 1.0.0, 1.0.1, 1.1.0 and 1.3.0.

## Version 1.3.0 — local validation, 2026-12-12

The full macOS arm64 suite passed with Python 3.14.6 and Git 2.54.0 (155 tests). Coverage includes divergent and ambiguous refs, incomplete local history and objects, sibling checkouts, untracked checkpoint collisions, explicit component coverage, replacement worktrees, ignored file conflicts, local squash preferences, Git remote identity, scoped preflight and redacted checkpoint proofs. The package tests extracted both plugin variants and exercised initialization, local inspection, doctor and verification.

In an independent offline resume exercise an agent selected the intended task among two similarly named branches, verified a local CSS edit, identified an untracked checkpoint collision in the original checkout and kept visual acceptance open. The project lacked a runnable screen for the requested viewport. Independent review also reproduced partial-clone and update failures that are now covered by regression tests.

Field observations compared three project layouts, selected task histories and locally cached tracking refs. A second inspection caught an ongoing rollout. Disposable copies of managed files from ten component targets accepted the update with no further changes on a repeat preview. Two customized workspace targets reported conflicts in two and five files respectively. Applying the conflicting plans to the copies left all original files unchanged. Projects, trackers and deployment environments were left untouched by this review.

The field exercise tested managed files and manifests only. Existing custom adapters need project-specific integration tests. Local refs can be stale. Remote identity checks compare declared URLs before local transport rewrites. GitHub CLI responses were simulated in tests. No hosted CI, production deployment, trusted interactive hooks or remote service writes were validated for 1.3.0. Older client and platform results below are historical.

## Version 1.2.0 — release and adoption checks, 2026-12-02

The complete suite passed on macOS with Python 3.14 (128 tests). GitLab adoption preserved an existing pipeline and a self-managed subgroup URL. A simulated pre-1.2 GitLab adapter retained its custom runtime through conflict resolution and a second update. A mixed-provider workspace used the component's own provider. Session tests distinguished browser, connector and older unscoped evidence. The [release commit workflow](https://github.com/lucaboy/project-framework/actions/runs/46916698891) passed all four jobs, covering the full suite on Linux and macOS and the Windows core subset.

Independent offline scenarios covered a read-only WordPress question after an opt-out, a specialist suggestion for a recurring REST contract gap, a mixed Confluence page with a simulated browser route, and a task split across sibling Git checkouts. A separate local Git exercise verified uncommitted changes in an existing sibling clone through a linked workspace worktree.

Read-only field checks compared two current workspace branches, five component branches, the corresponding project documentation and selected task histories. One project's central workspace was documented but could not be read through the available remote access. The comparisons informed the update rules. During subsequent adoption, the GitHub and self-managed GitLab coordination repositories passed their hosted pipelines. The GitLab adapter also passed all 27 project tests locally, including reconstruction of the upstream scripts. Five Bitbucket components passed their local push checks. Their feature branches were published and the two-file change was verified in pull requests targeting both protected branches. At the time of this check, all ten requests awaited reviewer approval.

## Version 1.0.0 — first public release, 2026-11-16

This report distinguishes automated checks, instruction-driven behavior and real-client/service limits. Private project names, identifiers and content are excluded.

### Automated checks

| Environment | Result | Scope |
| --- | --- | --- |
| macOS arm64 / Python 3.14 | 121 passed | Full local suite on a disposable package copy |
| macOS 15 Intel / Python 3.14 | 121 passed | Full hosted CI suite |
| Linux / Python 3.10 | 121 passed | Full hosted CI suite; declared minimum Python version |
| Linux / Python 3.14 | 121 passed | Full hosted CI suite |
| Native Windows / Python 3.14 | 28 passed, 2 skipped | 30 selected core cases; the skipped cases simulate POSIX locking |

[GitHub Actions](https://github.com/lucaboy/project-framework/actions) provides the actual per-commit results. The workflow declaration alone is not evidence of success. Linux arm64 container runs also passed. Native Windows coverage is a core subset, not the entire Unix suite.

- New projects, conservative adoption, provider/tracker combinations and repeated initialization.
- Preservation of code, documentation, CI, imports, hooks, overrides, permissions and project-owned edits.
- Workspace coordination with two repositories, separate proof records, worktrees and clone/resume.
- Interrupted initialization/update recovery, conflicts, malformed data, symlinks, reserved collisions and downgrade refusal.
- Empty, failed, timed-out and interrupted checks; changed commands, source files, verifier code, executable bits and submodules invalidating proof.
- Concurrent verification and metadata writes; one local checkpoint owner and preservation of simultaneous repository registrations.
- Confirmed content-language persistence through update/clone, explicit English-template update warnings, and preservation of project-owned human content.
- Publication-evidence invalidation when a source path or target page changes; exact preservation of mixed line endings outside managed sections.
- Bounded locking, explicit I/O errors, first-commit checkpoint warnings and session-bound access evidence.
- Windows Git path normalization, complete skill installation and template license notices.

All generated projects, installations, local remotes/clones/worktrees and dependency caches used temporary directories. No personal skill profile or customer project was modified by these tests.

The official skill validator, Python 3.10 grammar checks, JSON/YAML parsing, local reference checks, package extraction and isolated installation for both clients also passed. The entry instructions, generated workflow and supporting references were reviewed for consistent optional planning/documentation tools and project-specific choices. A disposable adoption preserved an existing plan and GitHub Issues configuration without installing OpenSpec. These checks validate packaging, generated instructions and script behavior, not model judgment.

The 1.0.0 package used `scripts/framework.py`, `project-framework` section markers, the `project_framework` map key and the session banner and recovery path for that version. Tests exercised recovery, managed-section updates, hook output and the hub schema.

Documentation coverage and usability are review obligations, not script-certified properties. Broad onboarding proposes an area/component tree with justified exceptions, maps each in-scope component to evidence and a document, and applies the template quality gate. Word counts alone do not establish completeness.

### Client and integration checks

| Check | Observed result | Limit |
| --- | --- | --- |
| Codex app-server 0.169.0-alpha.11.1 | Discovered `project-framework` with repository scope, enabled state, expected UI metadata and no load errors | Does not establish adherence by every model/client version |
| Fresh untrusted Codex project | Project hooks were not loaded; the client reported trust-dependent configuration disabled | Trusted interactive hook execution remains unverified |
| OpenSpec 2.0.0 | Temporary pinned installation initialized both clients, exposed six core workflows and passed `spec list --json` | OpenSpec remains optional; existing documents are not translated automatically |
| Independent forward scenarios | Conservative adoption preserved code/docs/CI, executed a real configured check and resumed from a clone; another scenario persisted a non-English language choice | Simulations do not guarantee every future agent follows the protocol |
| GitHub CLI and connector | Authenticated private repository reads succeeded; authorized branch pushes and PR creation were read back, with passing validation jobs | Branch policy and deploy consequences remain repository-specific |
| Atlassian connector | Project, board, issue and space reads succeeded; issue creation, assignment, transition and targeted description edits were read back | Sequential operations do not establish atomic claims across agents |
| Confluence | Eight pages and an owned generated map were published and read back; edited text, map JSON and ten existing diagram references were checked. A browser check confirmed revised text and one rendered diagram | This does not validate every page layout or changed diagram attachments |
| Release packaging | Archive extraction and isolated skill installation passed | Release assets must be compared with the published Git revision |

Service checks used explicitly authorized destinations. They do not establish general write permission or certify the applications described by the documentation. The command-level verification checks were also exercised on a private workspace with seven components, without running production deployment steps.

Confluence connector HTML and storage XML are distinct representations. Edits require the snapshot expected by the current connector schema and read-back verification. Existing diagram rendering does not prove attachment creation, replacement or synchronization. See [integration guidance](plugins/project-framework/skills/project-framework/references/integrations.md) and [official sources](docs/SOURCES.md).

### Guarantees and limitations

| Level | What is established |
| --- | --- |
| Scripts | Planned conservative writes, recovery checks, checkout/check-bound verification, explicit pending/failed outcomes and local metadata serialization covered by tests |
| Agent instructions | Language confirmation, authoritative sources, task claims, honest attestations, review and handoffs; these depend on agents respecting the protocol |
| Actual services/clients | OAuth, account permissions, quotas, page rendering, trusted hooks, cloud execution and remote mutations require destination-specific checks |

Claude Code CLI was unavailable. Hook commands passed local subprocess tests, but trusted interactive hook execution in both clients remains unverified. The 1.0.0 checks did not cover real-account Bitbucket access, distributed tracker claims or publication of changed diagram attachments. No cloud-agent implementation run was performed.

Local proofs do not attest ignored dependencies, environment variables or external services. Local locks coordinate cooperating commands in one checkout, not separate computers or manual editors. Forced termination and detached child processes are not a process sandbox. Updates do not automatically translate human content or delete obsolete files. A checkpoint cannot recover unpushed code, and a publication attestation is not an independent remote consistency check.

### Remaining validation gaps

- Trusted interactive hook execution in both clients and broader native Windows coverage.
- Bitbucket merge and post-merge pipeline outcomes on protected branches, and cloud-agent execution.
- Concurrent task claims across independent clients, including shared-account races.
- Publication of changed diagram attachments and browser checks across all affected pages.

Passing local or hosted checks does not remove these limitations. Repeat destination-specific checks when clients, permissions, commands or project state change.
