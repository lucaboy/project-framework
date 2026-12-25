# Contributing

## What belongs in this package

Keep the project's own instructions easy to find. Add guidance only when it preserves context across sessions, makes changes traceable or helps people understand the documentation.

A proposal for the core must meet all six conditions.

1. It serves one of those three goals.
2. An agent has made a specific mistake without it. Existing project instructions and official documentation leave that gap open.
3. It works across technology stacks or gives the project a place to record its own facts.
4. A file, command or result shows whether someone followed it. When a script or CI can enforce it, ship the check.
5. The guidance should still hold in a year.
6. A behavior evaluation compares the same request with and without the change.

| Outside the core | Why | What to include instead |
| --- | --- | --- |
| Design pattern catalogs | A general list can encourage unnecessary patterns | The project's rules and a command that checks each one |
| General security checklists | A reminder supplies no evidence | Commands that check dependencies and secrets, or an explicit gap |
| Technology guides | They duplicate documentation and go stale | Links to official sources for the version in use |
| A skill search before every task | Each new dependency adds instructions and requires trust in its publisher | One optional suggestion for a specific gap, reviewed at an exact version |
| Generated wikis, hosted memory and chat transcripts | Unreviewed material can mislead the next contributor | Short checkpoints and decisions confirmed by a person, stored in Git |
| Plugin hooks | They can affect unrelated projects | Hooks in projects that adopted the workflow |

The plugin has two skills. A third needs evidence that agents select the right skill more often. [Package tests](tests/test_plugin_packages.py) enforce a maximum of three.

## Text

- Lead with the reader's task. State when the instruction applies.
- Keep standing rules in `AGENTS.md`, steps in `.project/WORKFLOW.md` and explanations in `docs/GUIDE.md`.
- [Documentation tests](tests/test_documentation.py) check size limits, relative links and command names and options. Raise a limit only with evidence from an evaluation.
- Link to official documentation and primary specifications in [docs/SOURCES.md](docs/SOURCES.md). Record project test results and limitations in [VALIDATION.md](VALIDATION.md).

## Code

Support Python 3.10 and newer using the standard library. Preview setup and metadata changes by default and write them with `--apply`. Return exit code 2 when a check cannot run. Reproduce each defect in a failing test before fixing it.

From the repository root, run the suite with Git available on `PATH`.

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests
```

## Behavior evaluations

The [evaluation cases](plugins/project-framework/evals/) pair requests with observable outcomes. Review the fixtures and graders first. Running the following command uses your signed-in Claude Code account.

```sh
claude plugin eval plugins/project-framework --scaffold --no-publish --allow-tools Bash Edit Write
```

Compare the results with the previous release. Include failures and skipped cases in [VALIDATION.md](VALIDATION.md). Running a fixture alone checks only the starting state.

## Release

1. Set the same version in the root [README](README.md) and three files under `plugins/project-framework/` (`skills/project-framework/VERSION`, `plugin.json` and `.claude-plugin/plugin.json`). Package tests check that they agree.
2. Date the release in [CHANGELOG.md](CHANGELOG.md) and explain any upgrade steps for existing installations or projects.
3. Run the suite and `claude plugin validate --profile directory --strict plugins/project-framework`. Test installation in an empty profile. Record results and gaps in [VALIDATION.md](VALIDATION.md).
4. Merge, tag the release commit as `vX.Y.Z` and follow the [submission guide](packaging/SUBMISSION.md).
