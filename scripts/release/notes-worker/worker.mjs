const notesPath = /^\/gh-html\/([A-Za-z0-9-]+)\/([A-Za-z0-9_.-]+)\/([^/]+)$/;
const githubApi = 'https://api.github.com';
const userAgent = 'OpenMediaClient-Plezy-Release-Notes';
const githubTimeoutMs = 8000;
const githubRedirects = new Set([301, 302, 303, 307, 308]);
const maxGithubRedirects = 3;
const defaultGitHubBackoffMs = 60000;

class GitHubRateLimitError extends Error {}

function releaseKey(owner, repo, tag) {
  return `${owner.toLowerCase()}/${repo.toLowerCase()}/${tag}`;
}

async function githubRetryAt(response) {
  if (response.status !== 403 && response.status !== 429) return;

  const retryAfter = response.headers.get('Retry-After');
  const quotaExhausted = response.headers.get('X-RateLimit-Remaining') === '0';
  if (response.status === 403 && retryAfter === null && !quotaExhausted &&
      !/\brate limit\b/i.test(await response.text())) return;

  const now = Date.now();
  let retryAt = quotaExhausted ? Number(response.headers.get('X-RateLimit-Reset')) * 1000 : 0;
  if (!Number.isFinite(retryAt)) retryAt = 0;
  if (retryAfter !== null) {
    const retryAfterAt = /^\d+$/.test(retryAfter)
      ? now + Number(retryAfter) * 1000
      : Date.parse(retryAfter);
    if (Number.isFinite(retryAfterAt)) retryAt = Math.max(retryAt, retryAfterAt);
  }
  return retryAt > now ? retryAt : now + defaultGitHubBackoffMs;
}

function releaseNotFound() {
  return {
    body: 'Release not found',
    status: 404,
    headers: { 'Cache-Control': 'public, max-age=30' },
  };
}

async function getFromGitHub(url, options, fetchGitHub) {
  for (let redirects = 0; ; redirects++) {
    const response = await fetchGitHub(url, options);
    const location = response.headers.get('Location');
    if (!githubRedirects.has(response.status) || !location || redirects === maxGithubRedirects) {
      return response;
    }

    const target = new URL(location, url);
    if (target.origin !== githubApi || target.username || target.password) {
      return response;
    }
    await response.body?.cancel();
    url = target.href;
  }
}

async function renderReleaseNotes(owner, repo, tag, token, fetchGitHub) {
  const repositoryUrl = `${githubApi}/repos/${owner}/${repo}`;
  const headers = { Accept: 'application/vnd.github+json', 'User-Agent': userAgent };
  const requestOptions = { headers, redirect: 'manual' };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
    const repository = await getFromGitHub(repositoryUrl, requestOptions, fetchGitHub);
    if (repository.status === 404) {
      return releaseNotFound();
    }
    if (!repository.ok) {
      return { body: 'GitHub repository lookup failed', status: 502 };
    }
    if ((await repository.json()).private !== false) {
      return releaseNotFound();
    }
  }

  const release = await getFromGitHub(`${repositoryUrl}/releases/tags/${tag}`, requestOptions, fetchGitHub);
  if (release.status === 404) {
    return releaseNotFound();
  }
  if (!release.ok) {
    return { body: 'GitHub release lookup failed', status: 502 };
  }

  const { body, draft } = await release.json();
  if (draft) {
    return releaseNotFound();
  }

  const rendered = await fetchGitHub(`${githubApi}/markdown`, {
    ...requestOptions,
    method: 'POST',
    headers: { ...headers, Accept: 'text/html', 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: body ?? '', mode: 'gfm' }),
  });
  if (!rendered.ok) {
    return { body: 'GitHub Markdown rendering failed', status: 502 };
  }

  const html = await rendered.text();
  return {
    body: `<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
</head>
<body>
${html.trimEnd()}
</body>
</html>`,
    headers: {
      'Content-Type': 'text/html; charset=utf-8',
      'Cache-Control': 'public, max-age=14400, no-transform',
    },
  };
}

export class GitHubReleaseNotes {
  #inFlight = new Map();

  constructor(state, env) {
    this.storage = state.storage;
    this.token = env.GITHUB_TOKEN;
    state.blockConcurrencyWhile(async () => {
      this.retryAt = (await this.storage.get('retryAt')) ?? 0;
    });
  }

  async fetch(request) {
    const [, owner, repo, tag] = notesPath.exec(new URL(request.url).pathname);
    const key = releaseKey(owner, repo, tag);
    let render = this.#inFlight.get(key);
    if (!render) {
      render = this.#load(owner, repo, tag).finally(() => this.#inFlight.delete(key));
      this.#inFlight.set(key, render);
    }
    // Share the rendered data so each request owns its response body.
    const { body, ...options } = await render;
    return new Response(body, options);
  }

  async #load(owner, repo, tag) {
    const signal = AbortSignal.timeout(githubTimeoutMs);
    const fetchGitHub = async (url, options) => {
      if (Date.now() < this.retryAt) throw new GitHubRateLimitError();

      const response = await fetch(url, { ...options, signal });
      const retryAt = await githubRetryAt(response);
      if (retryAt === undefined) return response;

      if (retryAt > this.retryAt) {
        this.retryAt = retryAt;
        await this.storage.put('retryAt', retryAt);
      }
      throw new GitHubRateLimitError();
    };

    try {
      return await renderReleaseNotes(owner, repo, tag, this.token, fetchGitHub);
    } catch (error) {
      if (error instanceof GitHubRateLimitError) {
        const waitSeconds = Math.max(1, Math.ceil((this.retryAt - Date.now()) / 1000));
        return {
          body: 'GitHub rate limit reached',
          status: 503,
          headers: { 'Retry-After': String(waitSeconds) },
        };
      }
      return signal.aborted
        ? { body: 'GitHub request timed out', status: 504 }
        : { body: 'GitHub request failed', status: 502 };
    }
  }
}

export default {
  async fetch(request, env, ctx) {
    if (request.method !== 'GET' && request.method !== 'HEAD') {
      return new Response(null, { status: 405, headers: { Allow: 'GET, HEAD' } });
    }

    const url = new URL(request.url);
    const match = notesPath.exec(url.pathname);
    if (!match) {
      return new Response('Usage: /gh-html/{owner}/{repo}/{tag}', { status: 400 });
    }

    const [, owner, repo, tag] = match;
    // Share entries across equivalent URLs with different casing or query strings.
    const cacheKey = new Request(`${url.origin}/gh-html/${releaseKey(owner, repo, tag)}?render=v1`);
    const cache = caches.default;
    let response = await cache.match(cacheKey);
    if (!response) {
      const client = request.headers.get('CF-Connecting-IP') ?? 'unknown';
      try {
        const { success } = await env.RELEASE_NOTES_RATE_LIMITER.limit({ key: client });
        response = success
          ? await env.GITHUB_RELEASE_NOTES.getByName('github').fetch(url.origin + url.pathname)
          : new Response('Too many uncached release notes requests', { status: 429 });
      } catch {
        response = new Response('Release notes service unavailable', { status: 502 });
      }
      if (response.ok || response.status === 404) {
        ctx.waitUntil(cache.put(cacheKey, response.clone()));
      } else {
        response = new Response(response.body, response);
        response.headers.set('Cache-Control', 'no-store');
      }
    }
    return request.method === 'HEAD' ? new Response(null, response) : response;
  },
};
