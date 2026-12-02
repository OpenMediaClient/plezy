import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml


class ReleaseWorkflowTest(unittest.TestCase):
    def test_published_stable_drafts_can_dispatch_pages(self) -> None:
        root = Path(__file__).resolve().parents[3]
        dispatcher = yaml.load(
            (root / '.github/workflows/pages-on-release.yml').read_text(encoding='utf-8'),
            Loader=yaml.BaseLoader,
        )

        self.assertEqual(['published'], dispatcher['on']['release']['types'])
        self.assertIn('!github.event.release.prerelease', dispatcher['jobs']['publish']['if'])

    def test_worker_deployment_refreshes_pages_with_worker_download_links(self) -> None:
        root = Path(__file__).resolve().parents[3]
        workflow = yaml.load(
            (root / '.github/workflows/deploy-flatpak-downloads.yml').read_text(encoding='utf-8'),
            Loader=yaml.BaseLoader,
        )
        deploy = workflow['jobs']['deploy']
        steps = deploy['steps']
        worker = next(step for step in steps if 'versions deploy' in step.get('run', ''))
        refresh = next(step for step in steps if 'gh workflow run pages.yml' in step.get('run', ''))
        self.assertLess(steps.index(worker), steps.index(refresh))
        self.assertNotIn('continue-on-error', worker)
        self.assertNotIn('if', refresh)
        self.assertEqual(deploy['permissions']['actions'], 'write')
        self.assertEqual(refresh['run'], 'gh workflow run pages.yml --repo "$GITHUB_REPOSITORY" --ref main')

        pages = yaml.load((root / '.github/workflows/pages.yml').read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
        build = next(step for step in pages['jobs']['build']['steps'] if 'build_pages.sh' in step.get('run', ''))
        self.assertEqual(build.get('env', {}).get('VITE_FLATPAK_DOWNLOAD_REDIRECT'), 'true')

    def test_release_workflow_publishes_r2_then_promotes_the_release_and_dispatches_pages(self) -> None:
        root = Path(__file__).resolve().parents[3]
        workflow = yaml.load(
            (root / '.github/workflows/publish-flatpak.yml').read_text(encoding='utf-8'),
            Loader=yaml.BaseLoader,
        )
        self.assertIn('release_tag', workflow['on']['workflow_dispatch']['inputs'])
        steps = workflow['jobs']['publish']['steps']
        upload = next(index for index, step in enumerate(steps) if 'upload-repo.py' in step.get('run', ''))
        verify = next(index for index, step in enumerate(steps) if 'verify-public-repo.py' in step.get('run', ''))
        promote = next(index for index, step in enumerate(steps) if 'promote-release.py' in step.get('run', ''))
        self.assertLess(upload, verify)
        self.assertLess(verify, promote)
        self.assertNotIn('continue-on-error', steps[upload])
        self.assertNotIn('continue-on-error', steps[verify])
        self.assertNotIn('if', steps[promote])
        pages = workflow['jobs']['pages']
        self.assertEqual(pages['needs'], 'publish')
        self.assertTrue(any('gh workflow run pages.yml' in step.get('run', '') for step in pages['steps']))

        builder = yaml.load((root / '.github/workflows/build.yml').read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
        lock = workflow['jobs']['publish']['concurrency']
        self.assertEqual(lock, builder['jobs']['create-release']['concurrency'])
        self.assertEqual(lock['cancel-in-progress'], 'false')

    def test_a_queued_rebuild_cannot_replace_a_published_release(self) -> None:
        root = Path(__file__).resolve().parents[3]
        workflow = yaml.load((root / '.github/workflows/build.yml').read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
        validation = next(step['run'] for step in workflow['jobs']['create-release']['steps']
                          if step.get('name') == 'Validate release tag')
        with tempfile.TemporaryDirectory() as temporary:
            gh = Path(temporary) / 'gh'
            gh.write_text('#!/bin/sh\nprintf "3.0.0\\n"\n')
            gh.chmod(0o755)
            result = subprocess.run(['bash', '-e', '-c', validation], text=True, capture_output=True, env={
                **os.environ, 'RELEASE_TAG': '3.0.0', 'VERSION': '3.0.0',
                'GITHUB_REPOSITORY': 'OpenMediaClient/plezy', 'PATH': f"{temporary}:{os.environ['PATH']}",
            })

        self.assertNotEqual(result.returncode, 0)
        self.assertIn('already published', result.stderr)
