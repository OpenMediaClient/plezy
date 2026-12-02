import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import worker from './redirect.mjs';

const host = 'https://plezy.starlitluna.com';
const github = 'https://github.com/OpenMediaClient/plezy/releases';

test('redirects the latest bundle for both architectures to GitHub', async () => {
  for (const arch of ['x64', 'arm64']) {
    const name = `plezy-linux-${arch}.flatpak`;
    const response = worker.fetch(new Request(`${host}/flatpak/download/latest/${name}`));
    assert.equal(response.status, 302);
    assert.equal(response.headers.get('Location'), `${github}/latest/download/${name}`);
    assert.equal(response.headers.get('Cache-Control'), 'no-store');
    assert.equal(await response.text(), '');
  }
});

test('redirects HEAD for a specific stable release bundle', () => {
  const path = '/flatpak/download/3.0.0/plezy-linux-arm64.flatpak';
  const response = worker.fetch(new Request(host + path, { method: 'HEAD' }));
  assert.equal(response.status, 302);
  assert.equal(response.headers.get('Location'), `${github}/download/3.0.0/plezy-linux-arm64.flatpak`);
});

test('the Worker route leaves Flatpak summaries and objects on R2', () => {
  const config = JSON.parse(readFileSync(new URL('./wrangler.jsonc', import.meta.url)));
  assert.deepEqual(config.routes, [
    { pattern: 'plezy.starlitluna.com/flatpak/download/*', zone_name: 'starlitluna.com' },
  ]);
});

test('rejects other assets and methods', () => {
  const download = `${host}/flatpak/download/latest/`;
  assert.equal(worker.fetch(new Request(`${download}plezy-linux-x64.rpm`)).status, 404);
  assert.equal(worker.fetch(new Request(`${download}plezy-linux-x64.flatpak`, { method: 'POST' })).status, 405);
});
