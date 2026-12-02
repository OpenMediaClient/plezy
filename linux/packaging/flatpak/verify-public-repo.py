#!/usr/bin/env python3
"""Verify the signed Flatpak repository through its public URL."""

import argparse
from pathlib import Path
import subprocess
import tempfile
from urllib.error import URLError
from urllib.parse import urljoin
from urllib.request import Request, urlopen

from config import APP_ID, ARCHITECTURES, BRANCH, PUBLIC_KEY, REPOSITORY_URL


def verify_public_metadata(repository: Path, url: str) -> None:
    files = ["summary", "summary.sig", "summary.idx", "summary.idx.sig", "plezy.png"]
    files.extend(path.relative_to(repository).as_posix() for path in sorted((repository / "summaries").iterdir()))
    for name in files:
        expected = (repository / name).read_bytes()
        request = Request(urljoin(url, name), headers={
            "Cache-Control": "no-cache",
            "User-Agent": "Plezy-Flatpak-Publisher",
        })
        try:
            with urlopen(request, timeout=15) as response:
                if response.read(len(expected) + 1) != expected:
                    raise SystemExit(f"{request.full_url} differs from the exported Flatpak repository")
        except (URLError, TimeoutError) as error:
            raise SystemExit(f"Could not verify {request.full_url}: {error}") from error


def verify_public_refs(repository: Path, url: str) -> None:
    app_refs = [f"app/{APP_ID}/{arch}/{BRANCH}" for arch, _ in ARCHITECTURES.values()]
    catalogues = [f"appstream2/{arch}" for arch, _ in ARCHITECTURES.values()]
    with tempfile.TemporaryDirectory(prefix="plezy-flatpak-public-") as temporary:
        target = f"--repo={temporary}"
        subprocess.run(["ostree", target, "init", "--mode=archive"], check=True)
        subprocess.run([
            "ostree", target, "remote", "add", "--set=gpg-verify=true", "--set=gpg-verify-summary=true",
            f"--gpg-import={PUBLIC_KEY}", "plezy", url,
        ], check=True)
        subprocess.run(["ostree", target, "pull", "--mirror", "plezy", *app_refs, *catalogues],
                       check=True, timeout=600)
        for ref in app_refs + catalogues:
            expected = subprocess.check_output(["ostree", f"--repo={repository}", "rev-parse", ref])
            actual = subprocess.check_output(["ostree", target, "rev-parse", ref])
            if actual != expected:
                raise SystemExit(f"Public Flatpak ref {ref} differs from the exported repository")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", type=Path)
    parser.add_argument("--url", default=REPOSITORY_URL)
    args = parser.parse_args()
    url = args.url.rstrip("/") + "/"
    verify_public_metadata(args.repository, url)
    verify_public_refs(args.repository, url)


if __name__ == "__main__":
    main()
