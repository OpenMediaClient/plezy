#!/usr/bin/env python3
"""Export a signed Flatpak repository from Plezy's release bundles."""

import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess

from bundles import import_verified_bundle, read_ostree_file, verify_bundle_appstream, verify_repository_appstream
from config import APP_ID, ARCHITECTURES, BRANCH, HOMEPAGE, ICON_URL, PUBLIC_KEY, REPOSITORY_URL, RUNTIME_REPO


def write_remote_files(destination):
    key = base64.b64encode(PUBLIC_KEY.read_bytes()).decode("ascii")
    common = (
        f"Title=Plezy\nUrl={REPOSITORY_URL}\nHomepage={HOMEPAGE}\nIcon={ICON_URL}\nGPGKey={key}\n"
    )
    (destination / "plezy.flatpakrepo").write_text(
        f"[Flatpak Repo]\n{common}DefaultBranch={BRANCH}\n", encoding="utf-8",
    )
    (destination / "plezy.flatpakref").write_text(
        f"[Flatpak Ref]\n{common}Name={APP_ID}\nBranch={BRANCH}\nIsRuntime=false\n"
        f"SuggestRemoteName=plezy\nRuntimeRepo={RUNTIME_REPO}\n", encoding="utf-8",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", required=True, type=Path)
    parser.add_argument("--bundles", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--gpg-sign", required=True)
    parser.add_argument("--gpg-homedir", required=True, type=Path)
    args = parser.parse_args()

    release = json.loads(args.release.read_text())
    if release["prerelease"] or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", release["tag_name"]):
        parser.error("the selected GitHub release must be stable and use a semantic version tag")
    assets = {asset["name"]: asset for asset in release["assets"]}
    signing = [f"--gpg-sign={args.gpg_sign}", f"--gpg-homedir={args.gpg_homedir.resolve()}"]
    destination = args.output.resolve()
    icon = None
    for suffix, (arch, _) in ARCHITECTURES.items():
        name = f"plezy-linux-{suffix}.flatpak"
        bundle = args.bundles / name
        with bundle.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if assets.get(name, {}).get("digest") != f"sha256:{digest}":
            raise ValueError(f"{name} does not match the GitHub release digest")

        import_verified_bundle(bundle, arch, destination)
        verify_bundle_appstream(bundle, destination, arch, release["tag_name"], release.get("body") or "")
        if icon is None:
            icon = read_ostree_file(destination, f"app/{APP_ID}/{arch}/{BRANCH}",
                                   f"/files/share/icons/hicolor/256x256/apps/{APP_ID}.png")

    (destination / "plezy.png").write_bytes(icon)
    write_remote_files(destination)
    subprocess.run([
        "flatpak", "build-update-repo", "--title=Plezy", "--comment=Plezy Flatpak updates",
        f"--homepage={HOMEPAGE}", f"--icon={ICON_URL}", f"--default-branch={BRANCH}",
        f"--gpg-import={PUBLIC_KEY}", *signing, str(destination),
    ], check=True)
    for arch, _ in ARCHITECTURES.values():
        verify_repository_appstream(destination, arch, release["tag_name"], release.get("body") or "")


if __name__ == "__main__":
    main()
