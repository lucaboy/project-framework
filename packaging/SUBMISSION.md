# Publish the plugin

## Install from this repository

The [Codex marketplace](../.agents/plugins/marketplace.json) and [Claude Code marketplace](../.claude-plugin/marketplace.json) both point to [plugins/project-framework](../plugins/project-framework/). Users can [install from GitHub](../README.md#install) once the version is on `main`. Listing the plugin in a public directory is a separate step.

## Verify the release

Follow the [release checklist](../CONTRIBUTING.md#release). From the repository root, confirm that you are on the intended commit and have a clean checkout.

```sh
git status --short --branch
git log -1 --oneline
claude plugin validate --strict .claude-plugin/marketplace.json
claude plugin validate --profile directory --strict plugins/project-framework
claude --plugin-dir plugins/project-framework plugin details project-framework
python3 scripts/build_plugins.py
```

Expect two skills, `project-framework` and `resume-project-task`, with no plugin hooks or servers. The build checks that both manifests agree with `VERSION` and rejects uncommitted changes under the plugin directory. Use `--allow-dirty` only for local tests. It marks both archive names.

The build writes a ZIP per client to `dist/`. Each archive contains its own manifest. Evaluation cases stay in the repository. Compare the version and files with the release commit before submitting.

## Test an installation

Install the plugin in an empty profile for each client. In an empty directory with Git and Python 3.10 or newer available, ask the agent to preview setup.

> Preview a new project named Plugin Smoke Test in this directory. Use GitHub and GitHub Issues, with English for documents. Use local files only and wait for me before applying.

Confirm the preview lists the proposed files and leaves the directory empty. Ask the agent to apply it and check for `AGENTS.md`, `CLAUDE.md` and `.project/template-state.json`. Run `python3 scripts/project.py doctor` in the generated project. Expect `framework_ready` to be true. Application checks remain unconfigured until you supply commands.

Record the client versions, results and any skipped steps in [VALIDATION.md](../VALIDATION.md).

## Submit to a directory

| Directory | What to submit |
| --- | --- |
| [OpenAI Plugins](https://platform.openai.com/plugins) | Upload the Codex ZIP as a skills-only plugin. Check the listing, resolve automated findings and submit for review. After approval, choose when to publish. [Submission guide](https://developers.openai.com/plugins/deploy/submission) |
| [Claude](https://claude.ai/directory/manage) | Select a plugin bundle. Enter `lucaboy/project-framework`, the path `plugins/project-framework` and the branch or release tag to track. Validate the selected revision and submit it for review. [Submission guide](https://claude.com/docs/plugins/submit) |
