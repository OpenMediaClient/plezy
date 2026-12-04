import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

import yaml
from fdroidserver import common, index, metadata, update

from scripts.fdroid.verify_release import PACKAGE_ID

PROJECT_DIR = Path(__file__).resolve().parents[3]


class PublishCommandTest(unittest.TestCase):
    def test_fdroid_indexes_release_notes_for_every_abi(self) -> None:
        notes = "\n".join(f"- Fix playback for library {number}." for number in range(1, 23))
        version_codes = (1162, 2162, 4162)
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            shutil.copytree(PROJECT_DIR / 'scripts/fdroid/metadata', workspace / 'metadata')
            (workspace / 'config.yml').write_text('repo_name: Plezy\n', encoding='utf-8')
            verified = workspace / 'verified.json'
            verified.write_text(json.dumps({
                'release': {'notes': notes},
                'apks': [{'version_code': code, 'version_name': '3.1.0'} for code in version_codes],
            }), encoding='utf-8')
            subprocess.run([
                sys.executable, '-m', 'scripts.fdroid.site_config', str(workspace),
                str(workspace / f'metadata/{PACKAGE_ID}.yml'), str(verified),
            ], cwd=PROJECT_DIR, check=True, capture_output=True, text=True)

            config = yaml.safe_load((workspace / 'config.yml').read_text(encoding='utf-8'))
            common.fill_config_defaults(config)
            versions = [{
                'packageName': PACKAGE_ID, 'apkName': f'{PACKAGE_ID}_{code}.apk',
                'hashType': 'sha256', 'hash': '1' * 64, 'size': 1, 'versionCode': code,
            } for code in version_codes]
            with chdir(workspace), patch.object(update, 'config', config, create=True):
                apps = metadata.read_metadata()
                update.apply_info_from_latest_apk(apps, versions)
                update.insert_localized_app_metadata(apps)
                for apk in versions:
                    with self.subTest(version_code=apk['versionCode']):
                        version = index.convert_version(apk, apps[PACKAGE_ID], 'repo')
                        self.assertEqual({'en-US': notes}, version.get('whatsNew'))

    def test_preserves_an_already_published_destination(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            release = workspace / 'release.json'
            release.write_text('{}', encoding='utf-8')
            output = workspace / 'fdroid'
            repo = output / 'repo'
            repo.mkdir(parents=True)
            index = repo / 'entry.jar'
            index.write_bytes(b'existing index')
            status = output / 'status.json'
            status.write_text('existing release', encoding='utf-8')

            result = subprocess.run(
                ['bash', 'scripts/fdroid/publish.sh', str(release), str(output)],
                cwd=PROJECT_DIR,
                capture_output=True,
                text=True,
            )

            self.assertNotEqual(0, result.returncode)
            self.assertIn('Output directory already exists', result.stderr)
            self.assertEqual(b'existing index', index.read_bytes())
            self.assertEqual('existing release', status.read_text(encoding='utf-8'))
