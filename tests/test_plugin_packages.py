"""Exercise the distributed skill from both release layouts."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parent.parent
SKILL = Path("skills/project-framework")


class PluginPackageTests(unittest.TestCase):
    def test_each_archive_can_initialize_and_verify_a_project(self):
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            subprocess.run(
                [sys.executable, str(ROOT / "scripts/build_plugins.py"), "--output-dir", directory],
                check=True, capture_output=True,
            )
            payloads = []
            for client, manifest_path in (
                ("codex", "plugin.json"), ("claude-code", ".claude-plugin/plugin.json"),
            ):
                with self.subTest(client=client):
                    extracted = output / client
                    archive_path = output / f"project-framework-{client}-{version}.zip"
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
