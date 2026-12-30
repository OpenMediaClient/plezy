import json
import os
import re
import subprocess
import tarfile
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml


class ReleaseWorkflowTest(unittest.TestCase):
    def test_tagged_release_passes_the_finalized_notes_to_native_linux_packages(self) -> None:
        root = Path(__file__).resolve().parents[3]
        workflow = yaml.load((root / '.github/workflows/build.yml').read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
        notes = '## Playback\n\n- Resume progress at 100%.\n- Keep `$(literal)` intact.'
        with tempfile.TemporaryDirectory() as temporary:
            workspace = Path(temporary)
            recorder = workspace / 'python3'
            recorder.write_text(
                '#!/bin/sh\n'
                'case "$1" in */build-packages.py) ;; *) exit 0 ;; esac\n'
                'while [ "$#" -gt 0 ]; do\n'
                '  if [ "$1" = --release-notes ]; then cat "$2"; exit; fi\n'
                '  shift\n'
                'done\n', encoding='utf-8',
            )
            recorder.chmod(0o755)
            for arch in ('x64', 'arm64'):
                artifacts = workspace / f'artifacts/linux-{arch}'
                artifacts.mkdir(parents=True)
                with tarfile.open(artifacts / f'plezy-linux-{arch}.tar.gz', 'w:gz'):
                    pass

            for job, name, packages in (
                ('build-linux', 'Build Linux Packages', 1),
                ('package-rpm', 'Build and verify signed RPMs', 2),
            ):
                step = next(s for s in workflow['jobs'][job]['steps'] if s.get('name') == name)
                with self.subTest(job=job):
                    script = step['run'].replace('${{ matrix.arch }}', 'x64')
                    result = subprocess.run(['bash', '-e', '-c', script], cwd=workspace, text=True,
                                            capture_output=True, env={
                        **os.environ, 'PATH': f"{workspace}:{os.environ['PATH']}",
                        'RELEASE_TAG': '3.1.0', 'RELEASE_NOTES': notes, 'RUNNER_TEMP': temporary,
                        'BUNDLE_DIR': temporary, 'GITHUB_WORKSPACE': temporary,
                    })
                    self.assertEqual(0, result.returncode, result.stderr)
                    self.assertEqual((notes + '\n') * packages, result.stdout)
                    self.assertEqual('${{ inputs.release_notes }}', step['env']['RELEASE_NOTES'])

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

    def test_windows_updater_receives_signed_installer_and_rendered_notes(self) -> None:
        root = Path(__file__).resolve().parents[3]
        workflow = yaml.load((root / '.github/workflows/build.yml').read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
        generate = next(step['run'] for step in workflow['jobs']['create-release']['steps']
                        if step.get('name') == 'Generate appcast.xml')
        generate = (generate.replace('${{ steps.version.outputs.version }}', '4.5.6')
                    .replace('${{ steps.version.outputs.build_number }}', '789'))

        with tempfile.TemporaryDirectory() as temporary:
            artifact = Path(temporary) / 'artifacts/windows-installer'
            artifact.mkdir(parents=True)
            (artifact / 'win-ed-signature.txt').write_text('fixture-signature', encoding='utf-8')
            (artifact / 'win-installer-size.txt').write_text('1024', encoding='utf-8')

            subprocess.run(['bash', '-e', '-o', 'pipefail', '-c', generate], cwd=temporary, check=True,
                           capture_output=True, text=True, env={
                               **os.environ, 'GITHUB_SERVER_URL': 'https://github.com',
                               'GITHUB_REPOSITORY': 'OpenMediaClient/plezy',
                           })
            appcast = ET.parse(Path(temporary) / 'appcast.xml')

        sparkle = '{http://www.andymatuschak.org/xml-namespaces/sparkle}'
        expected_notes = 'https://plezy.starlitluna.com/gh-html/OpenMediaClient/plezy/4.5.6'
        self.assertEqual(appcast.findtext(f'./channel/item/{sparkle}releaseNotesLink'), expected_notes)
        enclosure, = appcast.findall('./channel/item/enclosure')
        self.assertEqual(enclosure.get(f'{sparkle}os'), 'windows')
        self.assertEqual(enclosure.get(f'{sparkle}edSignature'), 'fixture-signature')
        self.assertEqual(enclosure.get('length'), '1024')
        self.assertEqual(enclosure.get('url'),
                         'https://github.com/OpenMediaClient/plezy/releases/download/4.5.6/plezy-windows-installer.exe')

    def test_rpm_packaging_downloads_only_the_release_bundles(self) -> None:
        root = Path(__file__).resolve().parents[3]
        workflow = yaml.load((root / '.github/workflows/build.yml').read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
        downloads = [
            (step['with'].get('name'), step['with'].get('path'))
            for step in workflow['jobs']['package-rpm']['steps']
            if step.get('uses', '').startswith('actions/download-artifact@')
        ]

        self.assertCountEqual(downloads, [
            ('linux-x64', 'artifacts/linux-x64'),
            ('linux-arm64', 'artifacts/linux-arm64'),
        ])

    def test_release_jobs_wait_for_their_dependencies(self) -> None:
        root = Path(__file__).resolve().parents[3]
        workflow = yaml.load((root / '.github/workflows/build.yml').read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
        jobs = workflow['jobs']
        self.assertTrue({'build-ios', 'build-macos'}.isdisjoint(jobs))
        inputs = workflow['on']['workflow_dispatch']['inputs']
        self.assertEqual({name for name in inputs if name.startswith('build_')},
                         {'build_android', 'build_windows', 'build_linux'})
        platforms = {'build-android', 'build-windows', 'build-linux'}
        dependencies = {
            'sanity-checks': {'validate-trusted-ref'},
            **{job: {'sanity-checks'} for job in platforms},
            'package-windows': {'build-windows'},
            'package-rpm': {'validate-trusted-ref', 'build-linux'},
            'create-release': platforms | {'validate-trusted-ref', 'sanity-checks', 'package-windows', 'package-rpm'},
        }
        for job, expected in dependencies.items():
            with self.subTest(job=job):
                needs = jobs[job].get('needs', [])
                self.assertEqual({needs} if isinstance(needs, str) else set(needs), expected)

        self.assertEqual(jobs['create-release']['if'], "${{ inputs.release_tag != '' }}")
        self.assertEqual(jobs['sanity-checks']['if'],
                         '${{ inputs.build_android || inputs.build_windows || inputs.build_linux }}')

    def test_pr_jobs_use_the_required_check_names(self) -> None:
        root = Path(__file__).resolve().parents[3]
        workflow = yaml.load((root / '.github/workflows/ci.yml').read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
        self.assertEqual(
            {job: workflow['jobs'][job]['name'] for job in ('analyze', 'test', 'native-format')},
            {'analyze': 'Code Analysis', 'test': 'Unit Tests', 'native-format': 'Native Formatting'},
        )

    def test_native_formatting_runs_independently_and_skips_drafts(self) -> None:
        root = Path(__file__).resolve().parents[3]
        workflow = yaml.load((root / '.github/workflows/ci.yml').read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
        jobs = workflow['jobs']
        formatter = jobs['native-format']

        self.assertFalse(formatter.get('needs'))
        self.assertEqual(formatter['if'], jobs['changes']['if'])
        self.assertIn('native-format', jobs['sanity-ci']['needs'])

    def test_build_workflow_passes_full_suite_selection_to_sanity_ci(self) -> None:
        root = Path(__file__).resolve().parents[3]
        build = yaml.load((root / '.github/workflows/build.yml').read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
        call = build['jobs']['sanity-checks']
        sanity = yaml.load((root / call['uses']).read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
        selector = next(step for step in sanity['jobs']['changes']['steps'] if step.get('id') == 'select')
        declared_inputs = sanity['on']['workflow_call']['inputs']

        # Reusable workflows receive the caller's event and their own declared inputs.
        env = {'PATH': os.environ.get('PATH', os.defpath), 'GITHUB_EVENT_NAME': 'workflow_dispatch'}
        for name, value in selector.get('env', {}).items():
            reference = re.fullmatch(r'\$\{\{\s*inputs\.([\w-]+)\s*\}\}', value)
            if reference:
                input_name = reference[1]
                declaration = declared_inputs.get(input_name, {})
                value = call.get('with', {}).get(input_name, declaration.get('default', ''))
                if declaration.get('type') == 'boolean':
                    value = value.lower()
            env[name] = value

        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / 'outputs'
            subprocess.run(['bash', '-e', '-c', selector['run']], cwd=root, check=True,
                           env={**env, 'GITHUB_OUTPUT': str(output)})
            outputs = dict(line.split('=', 1) for line in output.read_text(encoding='utf-8').splitlines())

        self.assertIn('linux-packages', json.loads(outputs['jobs']))
