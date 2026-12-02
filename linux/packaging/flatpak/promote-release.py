#!/usr/bin/env python3
"""Promote the GitHub release selected for Flatpak publication."""

import argparse
import json
import os
from pathlib import Path
import subprocess


def release_snapshot(release):
    fields = ("id", "tag_name", "target_commitish", "draft", "prerelease", "body")
    assets = {asset["name"]: (asset["id"], asset.get("digest"), asset["state"]) for asset in release["assets"]}
    return tuple(release[field] for field in fields), assets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="Release metadata used to verify and export the Flatpak repository")
    args = parser.parse_args()
    verified = json.loads(args.snapshot.read_text())
    endpoint = f"repos/{os.environ['GITHUB_REPOSITORY']}/releases/{int(verified['id'])}"
    current = json.loads(subprocess.check_output(["gh", "api", endpoint]))
    if release_snapshot(current) != release_snapshot(verified):
        raise SystemExit(f"Release {verified['tag_name']} changed during Flatpak publication. Rerun publication.")
    subprocess.run(["gh", "api", "--method", "PATCH", endpoint, "-F", "draft=false", "-f", "make_latest=true"],
                   stdout=subprocess.DEVNULL, check=True)


if __name__ == "__main__":
    main()
