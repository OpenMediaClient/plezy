import { describe, expect, test } from 'bun:test';
import { fileURLToPath } from 'node:url';
import { ANDROID_INSTALL_URL, linuxArchitectures } from '../src/lib/content/downloads';
import { faqSchemaMainEntity, faqs, watchTogetherFaqAnswer } from '../src/lib/content/faqs';
import { csr as privacyCsr } from '../src/routes/privacy/+page';
import { flatpakRedirectsReady } from '../scripts/check-flatpak-redirects';
import worker from '../../linux/packaging/flatpak/worker/redirect.mjs';

test('links Android and Android TV downloads to the Plezy F-Droid repository', async () => {
	const downloadButtons = Bun.file(
		new URL('../src/lib/components/DownloadButtons.svelte', import.meta.url)
	);
	const scanPage = Bun.file(new URL('../src/routes/scan/+page.svelte', import.meta.url));

	expect(ANDROID_INSTALL_URL).toBe('https://openmediaclient.github.io/plezy/fdroid/');
	const pages = await Promise.all([downloadButtons.text(), scanPage.text()]);
	for (const page of pages) {
		expect(page).toContain('href={ANDROID_INSTALL_URL}');
	}
});

describe('Linux download inventory', () => {
	test('lists six unique formats in download menu order for x64 and ARM64', () => {
		const artifactNames = linuxArchitectures.map((architecture) =>
			architecture.formats.map(({ url }) => url.slice(url.lastIndexOf('/') + 1))
		);

		expect(linuxArchitectures.map(({ label }) => label)).toEqual(['x64 (Intel/AMD)', 'ARM64']);
		expect(artifactNames).toEqual([
			[
				'plezy-linux-x64.rpm',
				'plezy-linux-x64.deb',
				'plezy-linux-x64.flatpak',
				'plezy-linux-x64.AppImage',
				'plezy-linux-x64.pkg.tar.zst',
				'plezy-linux-x64.tar.gz'
			],
			[
				'plezy-linux-arm64.rpm',
				'plezy-linux-arm64.deb',
				'plezy-linux-arm64.flatpak',
				'plezy-linux-arm64.AppImage',
				'plezy-linux-arm64.pkg.tar.zst',
				'plezy-linux-arm64.tar.gz'
			]
		]);

		const urls = linuxArchitectures.flatMap((architecture) =>
			architecture.formats.map(({ url }) => url)
		);
		expect(new Set(urls).size).toBe(12);
		for (const url of urls) {
			const filename = url.slice(url.lastIndexOf('/') + 1);
			expect(url).toBe('https://github.com/OpenMediaClient/plezy/releases/latest/download/' + filename);
		}
	});

	test('requires working redirects for both Flatpak bundles before enabling them', async () => {
		expect(await flatpakRedirectsReady(async (request) => worker.fetch(request))).toBe(true);
		expect(await flatpakRedirectsReady(async (request) =>
			request.url.endsWith('arm64.flatpak') ? new Response(null, { status: 404 }) : worker.fetch(request)
		)).toBe(false);
	});

	test('the website and release command cover every Flatpak build target', () => {
		const inventory = Bun.spawnSync({
			cmd: ['python3', '-B', '-c', `
import json
import runpy

architectures = runpy.run_path('linux/packaging/flatpak/config.py')['ARCHITECTURES']
release_assets = runpy.run_path('scripts/release/deploy.py')['RELEASE_ASSET_NAMES']
print(json.dumps({
    'built': sorted(f'plezy-linux-{arch}.flatpak' for arch in architectures),
    'released': sorted(name for name in release_assets if name.endswith('.flatpak')),
}))
`],
			cwd: fileURLToPath(new URL('../..', import.meta.url)),
		});
		expect(inventory.exitCode).toBe(0);
		const { built, released } = JSON.parse(inventory.stdout.toString());
		const listed = linuxArchitectures.flatMap(({ formats }) => formats)
			.map(({ url }) => url.split('/').at(-1)!)
			.filter((name) => name.endsWith('.flatpak'))
			.sort();
		expect(released).toEqual(built);
		expect(listed).toEqual(built);
	});
});

describe('route content contracts', () => {
	test('uses the same Watch Together answer in the visible FAQ and FAQ schema', () => {
		const visibleFaq = faqs.find(({ id }) => id === 'watch-together');
		expect(visibleFaq).toBeDefined();
		expect(visibleFaq?.answer).toBe(watchTogetherFaqAnswer);

		const schemaFaq = faqSchemaMainEntity.find(({ name }) => name === visibleFaq?.question);
		expect(schemaFaq).toBeDefined();
		expect(schemaFaq?.acceptedAnswer.text).toBe(watchTogetherFaqAnswer);
	});

	test('keeps the privacy route server-rendered without client hydration', () => {
		expect(privacyCsr).toBe(false);
	});
});
