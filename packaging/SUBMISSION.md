# Plugin distribution

Build the two ZIPs from a Git checkout with Python 3.10 or newer and Git.

```sh
python3 scripts/build_plugins.py
```

The build reads `VERSION` and writes `dist/project-framework-codex-<version>.zip` and `dist/project-framework-claude-code-<version>.zip`. Each archive contains the same skill and a manifest for its target. The developer name in the manifests uses the repository owner's GitHub handle.

## Codex

Upload the Codex ZIP as a skills-only plugin. Select the verified publisher identity, check the imported listing and automated findings, then submit for review. Select **Publish** after approval. [OpenAI Plugins portal](https://platform.openai.com/plugins) · [Submission guide](https://developers.openai.com/plugins/deploy/submission)

The archive includes the listing name, description, category, source links and icon. The generated project templates include optional client hook configurations. The plugin manifest declares a skill and has no plugin-level lifecycle hooks or MCP server.

## Claude Code

Unpack the Claude Code ZIP into the root of a public GitHub repository or a dedicated plugin directory in one. Preserve the `.claude-plugin/` directory and the hidden templates under `skills/project-framework/assets/project/`. Provide that public repository and plugin path in the developer portal. The ZIP can also be loaded directly in a local Claude Code session. [Anthropic developer portal](https://claude.ai/directory/manage) · [Submission guide](https://claude.com/docs/plugins/submit)

```sh
claude plugin validate --profile directory --strict /path/to/plugin
claude --plugin-dir /path/to/plugin plugin details project-framework
```

## Reviewer smoke test

Open an empty local directory with Git and Python 3.10 or newer available. Select the plugin skill in Codex or invoke `/project-framework:project-framework` in Claude Code. Use this prompt.

> Preview a new project named Plugin Smoke Test in this directory. Use GitHub and GitHub Issues, with English as the project content language. Use local files only and wait for me to request applying the preview.

The preview should list the proposed files and leave the directory empty. Ask the assistant to apply the plan locally. Confirm that `AGENTS.md`, `CLAUDE.md` and `.project/template-state.json` exist and that `python3 scripts/project.py doctor` reports `framework_ready: true`. A fresh project reports its application checks as unconfigured until the user supplies commands.

## Local validation on November 17, 2026

- Codex CLI `0.169.0-alpha.11.1` installed the unpacked release from a temporary marketplace. The app server listed `project-framework:project-framework` as enabled and read it from the installed plugin cache.
- Claude Code `2.1.325` passed `plugin validate --profile directory --strict` and loaded the release ZIP with one skill. The validator suggested adding an install command once the directory listing is available.
- Both clients expanded the packaged skill in a turn against a local API fixture. The test in `tests/test_plugin_packages.py` separately ran preview, initialization, structural diagnosis and a configured project verification check from each extracted archive.
- Portal scans and public listing review are part of submission.
