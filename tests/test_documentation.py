"""The instructions are part of the product: links resolve, commands exist and texts stay short."""
import argparse
import contextlib
import importlib.util
import io
from pathlib import Path
import re
import shlex
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins/project-framework"
SKILL = PLUGIN / "skills/project-framework"
TEMPLATES = SKILL / "assets/project"
COMMON = TEMPLATES / "common"
FENCE = re.compile(r"```.*?```", re.S)
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")

# Bytes. These files compete with the project's own instructions for attention.
BUDGET = {COMMON / "AGENTS.md.tmpl": 2000, COMMON / ".project/WORKFLOW.md": 7000, COMMON / "docs/GUIDE.md": 4000,
          TEMPLATES / "component/AGENTS.md.tmpl": 1600, SKILL / "SKILL.md": 6500,
          PLUGIN / "skills/resume-project-task/SKILL.md": 5000, COMMON / ".project/INTEGRATIONS.md": 4000,
          COMMON / ".project/TEMPLATES.md": 2500, SKILL / "references/pages.md": 7000,
          SKILL / "references/workspace.md": 8000, SKILL / "references/onboarding.md": 7500}


def documents():
    return sorted(path for path in [*ROOT.glob("*.md"), *ROOT.glob("docs/*.md"), *ROOT.glob("packaging/*.md"),
                                    *PLUGIN.rglob("*.md"), *PLUGIN.rglob("*.tmpl")] if "evals" not in path.parts)


def anchors(text):
    """GitHub heading slugs, enough for the headings used here."""
    result = set()
    for heading in re.findall(r"^#{1,6} +(.+?) *$", FENCE.sub("", text), re.M):
        plain = re.sub(r"[`*]", "", re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading)).lower()
        result.add(re.sub(r"[^\w\- ]", "", plain).replace(" ", "-"))
    return result


def parser_of(path):
    """Return the real command-line parser without running a command."""
    spec = importlib.util.spec_from_file_location("documented_" + path.stem, path)
    module = importlib.util.module_from_spec(spec)
    captured = []

    def capture(self, *_args, **_kwargs):
        captured.append(self)
        raise SystemExit(0)

    with mock.patch.object(sys, "path", [str(path.parent), *sys.path]), mock.patch.object(sys, "argv", [str(path)]), \
            mock.patch.object(argparse.ArgumentParser, "parse_args", capture):
        spec.loader.exec_module(module)
        with contextlib.suppress(SystemExit):
            module.main()
    return captured[0]


class DocumentationTests(unittest.TestCase):
    def test_relative_links_and_anchors_resolve(self):
        broken = []
        for path in documents():
            text = path.read_text(encoding="utf-8")
            for target in LINK.findall(FENCE.sub("", text)):
                if re.match(r"[a-z]+:", target) or "@@" in target:
                    continue
                name, _, fragment = target.partition("#")
                linked = (path.parent / name).resolve() if name else path
                if not linked.exists():
                    broken.append(f"{path.relative_to(ROOT)}: {target}")
                elif fragment and fragment not in anchors(linked.read_text(encoding="utf-8")):
                    broken.append(f"{path.relative_to(ROOT)}: {target} (heading)")
        self.assertEqual(broken, [])

    def test_the_plugin_does_not_link_outside_itself(self):
        """An installed plugin has no repository around it."""
        outside = []
        for path in PLUGIN.rglob("*.md"):
            for target in LINK.findall(FENCE.sub("", path.read_text(encoding="utf-8"))):
                if not re.match(r"[a-z]+:|#", target):
                    linked = (path.parent / target.partition("#")[0]).resolve()
                    if PLUGIN not in linked.parents:
                        outside.append(f"{path.relative_to(ROOT)}: {target}")
        self.assertEqual(outside, [])

    def test_loaded_texts_stay_within_their_budget(self):
        for path, limit in BUDGET.items():
            self.assertLessEqual(path.stat().st_size, limit, path.relative_to(ROOT))

    def test_documented_commands_exist(self):
        parsers = {path.name: parser_of(path) for path in
                   (SKILL / "scripts/framework.py", COMMON / "scripts/project.py", COMMON / "scripts/preflight.py")}
        problems = []
        for path in documents():
            if path.name in {"VALIDATION.md", "CHANGELOG.md"}:
                continue  # They describe earlier versions too.
            text = path.read_text(encoding="utf-8").replace("\\\n", " ")
            for name, rest in re.findall(r"(framework|project|preflight)\.py ([^`\n]*)", text):
                try:
                    words = shlex.split(rest, comments=True)
                except ValueError:
                    words = rest.split()
                if not words or not re.fullmatch(r"[a-z]+", words[0]):
                    continue
                commands = next(action for action in parsers[name + ".py"]._actions
                                if isinstance(action, argparse._SubParsersAction)).choices
                if words[0] not in commands:
                    problems.append(f"{path.relative_to(ROOT)}: {name}.py {words[0]}")
                    continue
                command = commands[words[0]]
                if words[0] in {"preflight", "spec"}:
                    # These pass their arguments on; preflight's own options are checked there.
                    if words[0] == "spec":
                        continue
                    command = next(action for action in parsers["preflight.py"]._actions
                                   if isinstance(action, argparse._SubParsersAction)).choices["check"]
                known = set(command._option_string_actions)
                problems += [f"{path.relative_to(ROOT)}: {name}.py {words[0]} {word}" for word in words[1:]
                             if word.startswith("--") and word.split("=")[0].rstrip(".,;:)") not in known]
        self.assertEqual(problems, [])

    def test_instructions_do_not_state_what_an_agent_cannot_know(self):
        for path in (PLUGIN / "skills/resume-project-task/SKILL.md", TEMPLATES / "common/.project/WORKFLOW.md"):
            text = path.read_text(encoding="utf-8")
            with self.subTest(path=path.name):
                # After a rebase the recorded commit is missing although the work is there.
                self.assertNotIn("never pushed", text)
                self.assertRegex(text, r"git_head[^\n]*rebased")
        # A main branch copied from an example would switch off its detection.
        examples = re.findall(r"framework\.py init(?:.*\\\n)*.*", (PLUGIN / "skills/project-framework/SKILL.md").read_text(encoding="utf-8"))
        self.assertTrue(examples)
        self.assertFalse([example for example in examples if "--default-branch" in example])

    def test_ci_templates_pin_the_same_checkout_as_this_repository(self):
        pin = re.compile(r"actions/checkout@[0-9a-f]{40} # v[\d.]+")
        own = pin.findall((ROOT / ".github/workflows/validate.yml").read_text(encoding="utf-8"))
        generated = pin.findall((TEMPLATES / "github/.github/workflows/ci.yml").read_text(encoding="utf-8"))
        self.assertEqual(set(own), set(generated))


if __name__ == "__main__":
    unittest.main()
