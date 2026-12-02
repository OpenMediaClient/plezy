import { flatpakDownloadRedirect, linuxArchitectures, releaseAsset } from '../src/lib/content/downloads';

export async function flatpakRedirectsReady(check: (request: Request) => Promise<Response> = fetch) {
  const bundles = linuxArchitectures.flatMap(({ formats }) => formats
    .filter(({ url }) => url.endsWith('.flatpak'))
    .map(({ url }) => url.slice(url.lastIndexOf('/') + 1)));
  try {
    const ready = await Promise.all(bundles.map(async (bundle) => {
      const response = await check(new Request(flatpakDownloadRedirect(bundle), {
        method: 'HEAD',
        redirect: 'manual',
        signal: AbortSignal.timeout(5000),
      }));
      return response.status === 302 && response.headers.get('Location') === releaseAsset(bundle);
    }));
    return ready.length > 0 && ready.every(Boolean);
  } catch {
    return false;
  }
}

if (import.meta.main) console.log(await flatpakRedirectsReady());
