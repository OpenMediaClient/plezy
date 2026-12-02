import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


PROMOTER = Path(__file__).resolve().parents[1] / "promote-release.py"


class ReleasePromotionTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        self.snapshot = root / "snapshot.json"
        self.current = root / "current.json"
        self.patch = root / "patch.json"
        self.release = {
            "id": 314, "tag_name": "3.0.0", "target_commitish": "a" * 40,
            "body": "Verified notes", "draft": True, "prerelease": False,
            "assets": [
                {"name": "plezy-linux-x64.flatpak", "id": 77, "digest": "sha256:x64", "state": "uploaded"},
                {"name": "plezy-linux-arm64.flatpak", "id": 78, "digest": "sha256:arm64", "state": "uploaded"},
            ],
        }
        self.snapshot.write_text(json.dumps(self.release))
        gh = root / "gh"
        gh.write_text(
            f"#!{sys.executable}\n"
            "import json, os, pathlib, sys\n"
            "if 'PATCH' in sys.argv:\n"
            "    pathlib.Path(os.environ['FLATPAK_TEST_PATCH']).write_text(json.dumps(sys.argv[1:]))\n"
            "else:\n"
            "    print(pathlib.Path(os.environ['FLATPAK_TEST_CURRENT']).read_text())\n"
        )
        gh.chmod(0o755)
        self.env = {
            **os.environ, "PATH": f"{root}:{os.environ['PATH']}", "GITHUB_REPOSITORY": "OpenMediaClient/plezy",
            "FLATPAK_TEST_CURRENT": str(self.current), "FLATPAK_TEST_PATCH": str(self.patch),
        }

    def promote(self, current):
        self.current.write_text(json.dumps(current))
        return subprocess.run([sys.executable, str(PROMOTER), str(self.snapshot)], env=self.env,
                              capture_output=True, text=True)

    def test_publishes_the_verified_release_id(self):
        current = {**self.release, "assets": self.release["assets"][::-1]}
        result = self.promote(current)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.patch.read_text()), [
            "api", "--method", "PATCH", "repos/OpenMediaClient/plezy/releases/314",
            "-F", "draft=false", "-f", "make_latest=true",
        ])

    def test_keeps_the_release_as_a_draft_if_notes_or_a_bundle_changed(self):
        changed_asset = copy.deepcopy(self.release)
        changed_asset["assets"][1].update(id=103, digest="sha256:changed")
        for current in ({**self.release, "body": "New notes"}, changed_asset):
            with self.subTest(current=current):
                result = self.promote(current)

                self.assertNotEqual(result.returncode, 0)
                self.assertIn("changed", result.stderr)
                self.assertFalse(self.patch.exists())
