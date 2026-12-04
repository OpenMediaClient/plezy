import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import worker, { GitHubReleaseNotes } from './worker.mjs';

const notesUrl = 'https://plezy.starlitluna.com/gh-html/OpenMediaClient/plezy/3.1.0';
const repositoryApi = 'https://api.github.com/repos/OpenMediaClient/plezy';
const releaseApi = `${repositoryApi}/releases/tags/3.1.0`;
let durableObjects;
let durableObjectStorage;

test('the deployed Worker covers the appcast URL and protects GitHub cache misses', () => {
  const config = JSON.parse(readFileSync(new URL('./wrangler.jsonc', import.meta.url), 'utf8'));
  const { hostname } = new URL(notesUrl);
  assert.equal(config.main, 'worker.mjs');
  assert.deepEqual(config.routes, [{ pattern: `${hostname}/gh-html/*`, zone_name: 'starlitluna.com' }]);
  assert.equal(config.exports?.default?.cache?.enabled ?? config.cache?.enabled, true);
  assert.ok(config.ratelimits?.some(({ name }) => name === 'RELEASE_NOTES_RATE_LIMITER'));
  assert.deepEqual(config.durable_objects?.bindings, [
    { name: 'GITHUB_RELEASE_NOTES', class_name: GitHubReleaseNotes.name },
  ]);
  assert.ok(config.migrations?.some(({ new_sqlite_classes }) => new_sqlite_classes?.includes(GitHubReleaseNotes.name)));
});

test.beforeEach(() => {
  durableObjects = new Map();
  durableObjectStorage = new Map();
  const entries = new Map();
  globalThis.caches = {
    default: {
      async match(request) {
        return entries.get(request.url)?.clone();
      },
      async put(request, response) {
        entries.set(request.url, response.clone());
      },
    },
  };
});

test.afterEach(() => {
  delete globalThis.caches;
});

async function requestNotes(url = notesUrl, options, env = {}) {
  const pending = [];
  const response = await worker.fetch(new Request(url, options), {
    RELEASE_NOTES_RATE_LIMITER: { limit: async () => ({ success: true }) },
    GITHUB_RELEASE_NOTES: {
      getByName(name) {
        if (!durableObjects.has(name)) {
          let ready;
          if (!durableObjectStorage.has(name)) durableObjectStorage.set(name, new Map());
          const values = durableObjectStorage.get(name);
          const object = new GitHubReleaseNotes({
            storage: {
              async get(key) { return values.get(key); },
              async put(key, value) { values.set(key, value); },
            },
            blockConcurrencyWhile(callback) { ready = callback(); },
          }, env);
          durableObjects.set(name, {
            async fetch(url) {
              await ready;
              return object.fetch(new Request(url));
            },
          });
        }
        return durableObjects.get(name);
      },
    },
    ...env,
  }, {
    waitUntil(task) {
      pending.push(task);
    },
  });
  await Promise.all(pending);
  return response;
}

test('serves a tagged release as standalone GitHub-flavored HTML', async (t) => {
  const markdown = '## Fixes\n\n- Support `plezy://` links (#42).';
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    if (url === releaseApi) {
      return Response.json({ body: markdown });
    }

    assert.equal(url, 'https://api.github.com/markdown');
    assert.equal(options.method, 'POST');
    assert.deepEqual(JSON.parse(options.body), { text: markdown, mode: 'gfm' });
    return new Response('<h2>Fixes</h2>\n<ul>\n<li>Support <code class="notranslate">plezy://</code> links (#42).</li>\n</ul>');
  });

  const response = await requestNotes();

  assert.equal(response.status, 200);
  assert.equal(response.headers.get('Content-Type'), 'text/html; charset=utf-8');
  assert.equal(await response.text(), `<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
</head>
<body>
<h2>Fixes</h2>
<ul>
<li>Support <code class="notranslate">plezy://</code> links (#42).</li>
</ul>
</body>
</html>`);
});

test('authenticates the GitHub public repository, release and Markdown requests', async (t) => {
  const calls = [];
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push(url);
    assert.equal(new Headers(options.headers).get('Authorization'), 'Bearer fixture-token');
    assert.equal(options.redirect, 'manual');

    if (url === repositoryApi) {
      return Response.json({ private: false });
    }
    if (url === releaseApi) {
      return Response.json({ body: '## Fixes' });
    }
    return new Response('<h2>Fixes</h2>');
  });

  const response = await requestNotes(notesUrl, undefined, { GITHUB_TOKEN: 'fixture-token' });

  assert.equal(response.status, 200);
  assert.deepEqual(calls, [repositoryApi, releaseApi, 'https://api.github.com/markdown']);
  assert.match(await response.text(), /<h2>Fixes<\/h2>/);
});

test('renders release notes through a renamed GitHub repository URL', async (t) => {
  const oldRepository = 'https://api.github.com/repos/previous-owner/plezy';
  const movedRepository = 'https://api.github.com/repositories/12345';
  const tagPath = '/releases/tags/3.1.0';
  const githubResponses = new Map([
    [oldRepository, Response.redirect(movedRepository, 301)],
    [oldRepository + tagPath, Response.redirect(movedRepository + tagPath, 301)],
    [movedRepository, Response.json({ private: false })],
    [movedRepository + tagPath, Response.json({ body: '## Fixes' })],
    ['https://api.github.com/markdown', new Response('<h2>Fixes</h2>')],
  ]);
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(new Headers(options.headers).get('Authorization'), 'Bearer fixture-token');
    return githubResponses.get(url);
  });

  const oldNotesUrl = notesUrl.replace('OpenMediaClient', 'previous-owner');
  const response = await requestNotes(oldNotesUrl, undefined, { GITHUB_TOKEN: 'fixture-token' });

  assert.equal(response.status, 200);
  assert.match(await response.text(), /<h2>Fixes<\/h2>/);
});

test('keeps the GitHub token on the GitHub API host when a lookup redirects', async (t) => {
  const github = t.mock.method(globalThis, 'fetch', async () => {
    return Response.redirect('https://elsewhere.example/releases', 302);
  });

  const response = await requestNotes(notesUrl, undefined, { GITHUB_TOKEN: 'fixture-token' });

  assert.equal(response.status, 502);
  assert.deepEqual(github.mock.calls.map(({ arguments: [url] }) => url), [repositoryApi]);
});

test('keeps draft release notes off the public URL', async (t) => {
  const github = t.mock.method(globalThis, 'fetch', async (url) => {
    if (url === repositoryApi) {
      return Response.json({ private: false });
    }
    if (url === releaseApi) {
      return Response.json({ body: 'Unpublished notes', draft: true });
    }
    return new Response('<p>Unpublished notes</p>');
  });

  const response = await requestNotes(notesUrl, undefined, { GITHUB_TOKEN: 'fixture-token' });

  assert.equal(response.status, 404);
  assert.equal(await response.text(), 'Release not found');
  assert.equal(github.mock.callCount(), 2);
});

test('serves cached notes when GitHub becomes unavailable', async (t) => {
  const github = t.mock.method(globalThis, 'fetch', async (url) => {
    return url === releaseApi
      ? Response.json({ body: '## Fixes' })
      : new Response('<h2>Fixes</h2>');
  });

  const first = await requestNotes();
  assert.equal(first.status, 200);
  assert.equal(first.headers.get('Cache-Control'), 'public, max-age=14400, no-transform');
  github.mock.mockImplementation(async () => new Response(null, { status: 503 }));

  const cached = await requestNotes(`${notesUrl}?source=updater`);
  assert.equal(cached.status, 200);
  assert.equal(await cached.text(), await first.text());
});

test('concurrent requests for the same uncached release share one GitHub render', async (t) => {
  const markdownApi = 'https://api.github.com/markdown';
  const github = t.mock.method(globalThis, 'fetch', async (url) => {
    if (url.toLowerCase() === repositoryApi.toLowerCase()) {
      return Response.json({ private: false });
    }
    if (url.toLowerCase() === releaseApi.toLowerCase()) {
      return Response.json({ body: '## Fixes' });
    }
    assert.equal(url, markdownApi);
    return new Response('<h2>Fixes</h2>');
  });
  const env = { GITHUB_TOKEN: 'fixture-token' };
  const alternateUrl = notesUrl.replace('/OpenMediaClient/plezy/', '/openmediaclient/Plezy/');

  const responses = await Promise.all([
    requestNotes(notesUrl, { headers: { 'CF-Connecting-IP': '192.0.2.1' } }, env),
    requestNotes(`${alternateUrl}?source=updater`, { headers: { 'CF-Connecting-IP': '192.0.2.2' } }, env),
    requestNotes(notesUrl, { method: 'HEAD', headers: { 'CF-Connecting-IP': '192.0.2.3' } }, env),
  ]);

  assert.deepEqual(responses.map(({ status }) => status), [200, 200, 200]);
  const [first, second, head] = await Promise.all(responses.map((response) => response.text()));
  assert.match(first, /<h2>Fixes<\/h2>/);
  assert.equal(second, first);
  assert.equal(head, '');
  assert.deepEqual(github.mock.calls.map(({ arguments: [url] }) => url), [repositoryApi, releaseApi, markdownApi]);
});

test('keeps a recently missing release available as a 404 during a GitHub outage', async (t) => {
  const missingUrl = notesUrl.replace('3.1.0', 'missing-tag');
  const github = t.mock.method(globalThis, 'fetch', async () => new Response(null, { status: 404 }));

  const missing = await requestNotes(missingUrl);
  assert.equal(missing.status, 404);
  github.mock.mockImplementation(async () => new Response(null, { status: 503 }));

  const cached = await requestNotes(`${missingUrl}?source=updater`);
  assert.equal(cached.status, 404);
  assert.equal(await cached.text(), await missing.text());
});

test('rate-limits requests for uncached tags without blocking cached notes', async (t) => {
  const github = t.mock.method(globalThis, 'fetch', async (url) => {
    return url === releaseApi
      ? Response.json({ body: '## Fixes' })
      : new Response('<h2>Fixes</h2>');
  });
  const ip = '192.0.2.1';
  const options = { headers: { 'CF-Connecting-IP': ip } };
  assert.equal((await requestNotes(notesUrl, options)).status, 200);
  const upstreamRequests = github.mock.callCount();
  const env = {
    RELEASE_NOTES_RATE_LIMITER: {
      async limit({ key }) {
        return { success: key !== ip };
      },
    },
  };

  const limited = await requestNotes(notesUrl.replace('3.1.0', 'missing-tag'), options, env);
  const cached = await requestNotes(notesUrl, options, env);

  assert.equal(limited.status, 429);
  assert.equal(cached.status, 200);
  assert.equal(github.mock.callCount(), upstreamRequests);
});

test('honors GitHub backoff across clients, tags and Durable Object restarts', async (t) => {
  let now = Date.parse('2026-12-01T12:00:00Z');
  t.mock.method(Date, 'now', () => now);
  const available = async (url) => url === 'https://api.github.com/markdown'
    ? new Response('<h2>Fixes</h2>')
    : Response.json({ body: '## Fixes' });
  const github = t.mock.method(globalThis, 'fetch', available);
  const cached = await requestNotes();
  const firstClient = { headers: { 'CF-Connecting-IP': '192.0.2.1' } };
  const secondClient = { headers: { 'CF-Connecting-IP': '192.0.2.2' } };
  const firstTag = notesUrl.replace('3.1.0', '3.1.1');
  const secondTag = notesUrl.replace('3.1.0', '3.1.2');
  github.mock.mockImplementation(async () => new Response(null, {
    status: 429,
    headers: { 'Retry-After': '15' },
  }));

  const limited = await requestNotes(firstTag, firstClient);
  const callsAtBackoff = github.mock.callCount();
  assert.equal(limited.status, 503);
  assert.equal(limited.headers.get('Retry-After'), '15');
  github.mock.mockImplementation(available);

  now += 5000;
  const waiting = await requestNotes(secondTag, secondClient);
  assert.equal(waiting.status, 503);
  assert.equal(waiting.headers.get('Retry-After'), '10');
  assert.equal(await (await requestNotes(notesUrl, secondClient)).text(), await cached.text());
  assert.equal(github.mock.callCount(), callsAtBackoff);

  durableObjects.clear();
  now += 1000;
  const afterRestart = await requestNotes(secondTag, secondClient);
  assert.equal(afterRestart.status, 503);
  assert.equal(afterRestart.headers.get('Retry-After'), '9');
  assert.equal(github.mock.callCount(), callsAtBackoff);

  now += 9000;
  assert.equal((await requestNotes(secondTag, secondClient)).status, 200);
});

test('returns a gateway error if GitHub drops the connection on a cache miss', async (t) => {
  t.mock.method(globalThis, 'fetch', async () => {
    throw new TypeError('Connection reset');
  });

  const response = await requestNotes();

  assert.equal(response.status, 502);
  assert.equal(response.headers.get('Cache-Control'), 'no-store');
  assert.equal(await response.text(), 'GitHub request failed');
});

test('answers HEAD with the release notes headers and an empty body', async (t) => {
  t.mock.method(globalThis, 'fetch', async (url) => {
    return url === releaseApi
      ? Response.json({ body: '## Fixes' })
      : new Response('<h2>Fixes</h2>');
  });

  const response = await requestNotes(notesUrl, { method: 'HEAD' });
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('Content-Type'), 'text/html; charset=utf-8');
  assert.equal(await response.text(), '');
});

test('rejects unsupported methods at the public release-notes URL', async (t) => {
  t.mock.method(globalThis, 'fetch', async () => {
    assert.fail('Unsupported methods must not call GitHub');
  });

  const response = await requestNotes(notesUrl, { method: 'POST' });
  assert.equal(response.status, 405);
  assert.equal(response.headers.get('Allow'), 'GET, HEAD');
});
