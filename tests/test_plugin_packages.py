"""Exercise the distributed skill from both release layouts."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins/project-framework"
SKILL = Path("skills/project-framework")


def read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


class PluginPackageTests(unittest.TestCase):
    def test_manifests_marketplaces_and_version_agree(self):
        version = (PLUGIN / SKILL / "VERSION").read_text(encoding="utf-8").strip()
        codex = read("plugins/project-framework/plugin.json")
        claude = read("plugins/project-framework/.claude-plugin/plugin.json")
        # Codex rejects newer schema versions of the portable manifest.
        self.assertEqual(codex.pop("$schema"), "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json")
        listing = codex.pop("extensions")["com.openai"]
        self.assertEqual(codex, claude)
        self.assertEqual((claude["name"], claude["version"]), ("project-framework", version))
        self.assertIn(f"**Version {version} ", (ROOT / "README.md").read_text(encoding="utf-8"))
        for relative in (listing["interface"]["composerIcon"], listing["interface"]["logo"], listing["onboardingSkill"]):
            self.assertTrue((PLUGIN / relative).is_file(), relative)
        entry, = read(".claude-plugin/marketplace.json")["plugins"]
        self.assertEqual((entry["name"], entry["source"]), ("project-framework", "./plugins/project-framework"))
        entry, = read(".agents/plugins/marketplace.json")["plugins"]
        self.assertEqual((entry["name"], entry["source"]["path"]), ("project-framework", "./plugins/project-framework"))
        self.assertEqual((PLUGIN / "LICENSE").read_bytes(), (ROOT / "LICENSE").read_bytes())
        self.assertEqual((PLUGIN / ".claude-plugin/icon.png").read_bytes(), (PLUGIN / "assets/icon.png").read_bytes())

    def test_plugin_stays_small_and_free_of_session_hooks(self):
        """Plugin hooks run in every project of the user and exclude the package from the Codex directory."""
        skills = sorted(path.parent for path in (PLUGIN / "skills").glob("*/SKILL.md"))
        self.assertLessEqual(len(skills), 3, "See the perimeter rule in CONTRIBUTING.md before adding a skill.")
        for skill in skills:
            text = (skill / "SKILL.md").read_text(encoding="utf-8")
            header = text.split("---\n")[1]
            fields = dict(line.split(": ", 1) for line in header.splitlines())
            self.assertEqual(fields["name"], skill.name)
            self.assertLessEqual(len(fields["description"]), 600)
            self.assertLessEqual(set(fields), {"name", "description", "license", "compatibility"})
            self.assertLessEqual(len(text.encode("utf-8")), 8000)
        for name in ("hooks", "commands", "agents", ".mcp.json"):
            self.assertFalse((PLUGIN / name).exists(), name)
        self.assertFalse([path for path in PLUGIN.rglob("*") if path.is_symlink()])

    def test_each_archive_can_initialize_and_verify_a_project(self):
        version = (PLUGIN / SKILL / "VERSION").read_text(encoding="utf-8").strip()
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            subprocess.run(
                [sys.executable, str(ROOT / "scripts/build_plugins.py"), "--allow-dirty", "--output-dir", directory],
                check=True, capture_output=True,
            )
            payloads = []
            for client, manifest_path in (
                ("codex", "plugin.json"), ("claude-code", ".claude-plugin/plugin.json"),
            ):
                with self.subTest(client=client):
                    extracted = output / client
                    archive_path = output / f"project-framework-{client}-{version}-dirty.zip"
                    with ZipFile(archive_path) as archive:
                        self.assertIsNone(archive.testzip())
                        self.assertNotIn("hooks/hooks.json", archive.namelist())
                        manifest = json.loads(archive.read(manifest_path))
                        self.assertEqual(manifest["version"], version)
                        self.assertEqual(manifest["name"], "project-framework")
                        if client == "codex":
                            listing = manifest["extensions"]["com.openai"]["interface"]
                            for key in ("composerIcon", "logo"):
                                self.assertIn(listing[key].removeprefix("./"), archive.namelist())
                        payloads.append({
                            name: archive.read(name) for name in archive.namelist()
                            if name.startswith(SKILL.as_posix() + "/")
                        })
                        archive.extractall(extracted)

                    project = output / f"{client} smoke project"
                    generator = extracted / SKILL / "scripts/framework.py"
                    init = [sys.executable, str(generator), "init", str(project), "--name",
                            "Plugin Smoke Test", "--provider", "github", "--tracker", "github", "--git"]
                    subprocess.run(init, check=True, capture_output=True)
                    self.assertFalse(project.exists())
                    subprocess.run([*init, "--apply"], check=True, capture_output=True)
                    inspected = subprocess.run([sys.executable, str(generator), "inspect", str(project)],
                                               check=True, capture_output=True)
                    report = json.loads(inspected.stdout)
                    self.assertEqual(report["status"], "inspected")
                    self.assertEqual(report["skill_version"], version)
                    self.assertEqual(report["checkouts"][0]["working_template"]["version"], version)
                    for name in ("AGENTS.md", "CLAUDE.md", ".gitignore", ".codex/hooks.json",
                                 ".claude/settings.json", ".github/workflows/ci.yml"):
                        self.assertTrue((project / name).is_file(), name)

                    config = project / ".project/config.json"
                    settings = json.loads(config.read_text(encoding="utf-8"))
                    settings["commands"] = [[sys.executable, "-c", "from pathlib import Path; "
                                              "assert Path('AGENTS.md').is_file()"]]
                    config.write_text(json.dumps(settings), encoding="utf-8")
                    for action in ("doctor", "verify"):
                        subprocess.run([sys.executable, "scripts/project.py", action],
                                       cwd=project, check=True, capture_output=True)
            self.assertEqual(len(payloads), 2)
            self.assertEqual(payloads[0], payloads[1])
