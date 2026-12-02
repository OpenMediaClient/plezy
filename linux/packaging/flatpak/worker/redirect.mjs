const releaseUrl = 'https://github.com/OpenMediaClient/plezy/releases/';
const downloadPath = /^\/flatpak\/download\/(latest|[0-9]+\.[0-9]+\.[0-9]+)\/(plezy-linux-(?:x64|arm64)\.flatpak)$/;

export default {
  fetch(request) {
    if (request.method !== 'GET' && request.method !== 'HEAD') {
      return new Response(null, { status: 405, headers: { Allow: 'GET, HEAD' } });
    }

    const match = downloadPath.exec(new URL(request.url).pathname);
    if (!match) {
      return new Response(null, { status: 404 });
    }

    const [, tag, filename] = match;
    const latest = tag === 'latest';
    const assetPath = latest ? 'latest/download' : `download/${tag}`;
    return new Response(null, {
      status: 302,
      headers: {
        Location: `${releaseUrl}${assetPath}/${filename}`,
        'Cache-Control': latest ? 'no-store' : 'public, max-age=86400',
      },
    });
  },
};
