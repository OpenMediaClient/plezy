#!/usr/bin/env python3
"""Verify that both release bundles are signed by the pinned Plezy key."""

import argparse
from pathlib import Path
import tempfile

from bundles import import_verified_bundle, verify_bundle_appstream
from config import ARCHITECTURES


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundles", type=Path)
    parser.add_argument("--version")
    parser.add_argument("--release-notes", type=Path)
    args = parser.parse_args()
    if bool(args.version) != bool(args.release_notes):
        parser.error("--version and --release-notes must be used together")
    notes = args.release_notes.read_text(encoding="utf-8") if args.release_notes else None
    with tempfile.TemporaryDirectory(prefix="plezy-flatpak-verify-") as temporary:
        repository = Path(temporary) / "repo"
        for suffix, (arch, _) in ARCHITECTURES.items():
            bundle = args.bundles / f"plezy-linux-{suffix}.flatpak"
            import_verified_bundle(bundle, arch, repository)
            if notes is not None:
                verify_bundle_appstream(bundle, repository, arch, args.version, notes)


if __name__ == "__main__":
    main()
