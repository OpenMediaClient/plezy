import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


UPLOADER = Path(__file__).resolve().parents[1] / "upload-repo.py"


@unittest.skipUnless(shutil.which("rclone"), "rclone is required")
class RepositoryUploadTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        root = Path(workspace.name)
        self.bucket = root / "bucket"
        self.bucket.mkdir()
        self.repo = root / "repo"
        (self.repo / "objects").mkdir(parents=True)
        (self.repo / "objects/new.filez").write_bytes(b"new bytes")
        (self.repo / "summary").write_bytes(b"new summary")
        self.env = {
            **os.environ,
            "RCLONE_CONFIG_R2_TYPE": "alias",
            "RCLONE_CONFIG_R2_REMOTE": str(root),
        }

    def publish(self):
        return subprocess.run(
            [sys.executable, str(UPLOADER), str(self.repo), "r2:bucket"],
            capture_output=True, text=True, env=self.env,
        )

    def record_obsolete_objects(self):
        published = self.bucket / "flatpak"
        (published / "objects").mkdir(parents=True)
        (published / "summaries").mkdir()
        (published / "objects/obsolete.filez").write_bytes(b"old object")
        (published / "summaries/obsolete.gz").write_bytes(b"old indexed summary")
        (published / "summary").write_bytes(b"old summary")
        result = self.publish()
        self.assertEqual(result.returncode, 0, result.stderr)
        return published

    def age_obsolete_objects(self):
        state = self.bucket / "flatpak-prune.json"
        candidates = json.loads(state.read_text())
        self.assertEqual(set(candidates), {"objects/obsolete.filez", "summaries/obsolete.gz"})
        state.write_text(json.dumps(dict.fromkeys(candidates, 1)))

    def test_prunes_only_aged_objects_and_indexed_summaries_absent_from_the_new_repo(self):
        published = self.record_obsolete_objects()
        obsolete = published / "objects/obsolete.filez"
        obsolete_summary = published / "summaries/obsolete.gz"
        outside_repo = self.bucket / "objects/obsolete.filez"
        outside_repo.parent.mkdir()
        outside_repo.write_bytes(b"unrelated data")

        # Even an object uploaded long ago may belong to a just-replaced summary.
        os.utime(obsolete, (1, 1))
        result = self.publish()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(obsolete.is_file())
        self.assertTrue(obsolete_summary.is_file())

        self.age_obsolete_objects()
        result = self.publish()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(obsolete.is_file())
        self.assertTrue(obsolete_summary.is_file())

        with (self.bucket / "padding").open("wb") as data:
            existing_bytes = sum(path.stat().st_size for path in self.bucket.rglob("*") if path.is_file())
            data.truncate(1_000_000_000 - existing_bytes)
        (self.repo / "objects/obsolete.filez").write_bytes(obsolete.read_bytes())
        result = self.publish()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(obsolete.is_file())
        self.assertFalse(obsolete_summary.exists())
        self.assertEqual((published / "objects/new.filez").read_bytes(), b"new bytes")
        self.assertTrue(outside_repo.is_file())
        self.assertEqual(json.loads((self.bucket / "flatpak-prune.json").read_text()), {})

    def test_pruning_makes_space_before_the_upload(self):
        published = self.record_obsolete_objects()
        self.age_obsolete_objects()
        obsolete = published / "objects/obsolete.filez"
        with obsolete.open("wb") as data:
            data.truncate(9_999_999_890)
        (self.repo / "objects/another.filez").write_bytes(b"new data" * 20)

        result = self.publish()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(obsolete.exists())
        self.assertTrue((published / "objects/another.filez").is_file())

    def test_interrupted_publication_does_not_mark_current_objects_obsolete(self):
        published = self.record_obsolete_objects()
        self.age_obsolete_objects()
        (self.repo / "objects/new.filez").unlink()
        obsolete = published / "objects/obsolete.filez"
        (self.repo / "objects/obsolete.filez").write_bytes(obsolete.read_bytes())
        rclone = shutil.which("rclone")
        tools = self.bucket.parent / "tools"
        tools.mkdir()
        interceptor = tools / "rclone"
        interceptor.write_text(
            '#!/bin/sh\n'
            'for arg do\n'
            '    if [ "$1" = copy ] && [ "$arg" = --include ]; then exit 1; fi\n'
            'done\n'
            'exec "$REAL_RCLONE" "$@"\n'
        )
        interceptor.chmod(0o755)
        self.env.update(PATH=f"{tools}:{self.env['PATH']}", REAL_RCLONE=rclone)

        result = self.publish()

        self.assertNotEqual(result.returncode, 0)
        state = json.loads((self.bucket / "flatpak-prune.json").read_text())
        self.assertEqual(state, {"summaries/obsolete.gz": 1})
        self.assertEqual((published / "summary").read_bytes(), b"new summary")
        self.assertTrue(obsolete.is_file())
        self.assertTrue((published / "objects/new.filez").is_file())

    def test_over_budget_upload_leaves_the_bucket_unchanged(self):
        published = self.bucket / "flatpak"
        published.mkdir()
        summary = published / "summary"
        summary.write_bytes(b"old summary")
        with (self.bucket / "other-data").open("wb") as data:
            data.truncate(9_999_999_980)

        result = self.publish()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("10 GB", result.stderr)
        self.assertEqual(summary.read_bytes(), b"old summary")
        self.assertFalse((published / "objects/new.filez").exists())

    def test_reusing_an_existing_object_does_not_spend_the_budget_twice(self):
        published = self.bucket / "flatpak"
        (published / "objects").mkdir(parents=True)
        existing = published / "objects/new.filez"
        existing.write_bytes(b"new bytes")
        with (self.bucket / "other-data").open("wb") as data:
            data.truncate(9_999_999_979)

        result = self.publish()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((published / "summary").read_bytes(), b"new summary")
        self.assertEqual(existing.read_bytes(), b"new bytes")

    def test_republishing_repairs_wrong_bytes_at_an_existing_object_key(self):
        published = self.bucket / "flatpak"
        (published / "objects").mkdir(parents=True)
        existing = published / "objects/new.filez"
        existing.write_bytes(b"bad bytes")
        timestamp = (self.repo / "objects/new.filez").stat().st_mtime_ns
        os.utime(existing, ns=(timestamp, timestamp))

        result = self.publish()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(existing.read_bytes(), b"new bytes")
        self.assertEqual((published / "summary").read_bytes(), b"new summary")

    def test_repair_reserves_space_before_replacing_the_bad_object(self):
        published = self.bucket / "flatpak"
        (published / "objects").mkdir(parents=True)
        existing = published / "objects/new.filez"
        existing.write_bytes(b"bad bytes")
        with (self.bucket / "other-data").open("wb") as data:
            data.truncate(9_999_999_979)

        result = self.publish()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("10 GB", result.stderr)
        self.assertEqual(existing.read_bytes(), b"bad bytes")
        self.assertFalse((published / "summary").exists())

    def test_rejects_uploads_requiring_multipart_storage(self):
        with (self.repo / "objects/new.filez").open("wb") as data:
            data.truncate(4 * 1024**3)
        tools = self.bucket.parent / "bin"
        tools.mkdir()
        rclone = tools / "rclone"
        rclone.write_text("#!/bin/sh\nif [ \"$1\" = lsjson ]; then echo '[]'; else touch \"$RCLONE_WRITE\"; fi\n")
        rclone.chmod(0o755)
        marker = tools / "attempted-upload"
        self.env.update(PATH=f"{tools}:{self.env['PATH']}", RCLONE_WRITE=str(marker))

        result = self.publish()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("single R2 upload", result.stderr)
        self.assertFalse(marker.exists())
