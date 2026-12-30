#!/usr/bin/env bash
# Move Plezy's native mpv dependency to an exact commit of the unified
# mpv-build repository (github.com/OpenMediaClient/mpv-build).
#
# Why this exists: the unified repo publishes content-addressed binaries on
# every push to main -- each asset is named after a hash of the inputs that
# produced it, so the artifacts for any commit stay downloadable forever and
# are never overwritten. A commit, not a semver tag, is therefore the unit
# Plezy pins: picking up an mpv or FFmpeg patch no longer requires cutting a
# release upstream.
#
# Android, Linux and Windows consume mpv-build.lock.json. Gradle verification
# metadata must move with it because Gradle checks the AAR's SHA-256 whenever
# it resolves the dependency. The legacy Apple projects stay at their old pins.
# JSON cannot carry comments, so its schema lives here:
#
#   {
#     "formatVersion": 1,
#     "repo": "OpenMediaClient/mpv-build", the GitHub repo the commit lives in
#     "commit": "<full-40-char-sha>",       source of the published manifests
#     "artifacts": {                        one entry per published non-apple group
#       "android": {                        the mpv-android library (artifacts.json's
#                                           mpv-android entry), resolved by Gradle
#         "assetBase": "https://...",       release download base for the asset
#         "aar": {
#           "key": "<12-hex>",             its content-address key: the version Gradle resolves
#           "asset": "mpv-android-<key>.aar", downloaded as <assetBase>/<asset>
#           "checksum": "<sha256>"          of the complete AAR
#         },
#         "symbols": {                      optional: the AAR's debug files, per ABI
#           "<abi>": {                      arm64-v8a | armeabi-v7a | x86 | x86_64
#             "asset": "<file name>",       a zip, downloaded as <assetBase>/<asset>
#             "checksum": "<sha256>"        of the complete zip
#           }
#         }
#       },
#       "<group>": {                        linux | windows
#         "key": "<12-hex>",               the group's content-address key
#         "assetBase": "https://...",       release download base for the assets
#         "assets": {                       one entry per platform variant
#           "<variant>": {                  a CPU architecture
#             "asset": "<file name>",       downloaded as <assetBase>/<asset>
#             "checksum": "<sha256>"        of the complete asset file
#           }
#         },
#         "symbols": {                      optional: debug files for the shipped
#           "<variant>": {                  libraries, keyed like assets
#             "asset": "<file name>",       a zip, downloaded as <assetBase>/<asset>
#             "checksum": "<sha256>"        of the complete zip
#           }
#         }
#       }
#     }
#   }
#
# The artifacts map is extracted from artifacts.json at the pinned commit;
# groups that commit has not published yet are omitted, and each omission is
# noted on stdout. Android records the mpv-android AAR alone. Every other
# group records its one per-variant native library; a packaged artifact there
# (a single asset with no per-variant trees) is not consumed and is likewise
# omitted with a note. A library's `symbols` map is copied from the same
# artifacts.json entry; a commit published before mpv-build shipped debug
# files has none, and its omission is noted the same way.
# scripts/release/upload_symbols.dart downloads, verifies and uploads them.
# mpv-build uploads each publish run's binaries to a release of its own and
# records that release as an `assetBase` beside each asset's name, falling
# back to its group's legacy `assetBase` for assets published before; a
# library left unchanged keeps the release of the run that built it. The
# lock's `assetBase` is the one release every asset it records for the group
# resolves to, and a group whose recorded assets sit in more than one release
# is refused rather than written with a URL that would 404.
# Serialization is deterministic: two-space indent, sorted keys, trailing
# newline. Consumers must fail when their group is missing rather than fall
# back to an unpinned source.
#
# Usage:
#   scripts/set_native_revision.sh <full-40-char-commit-sha> [--repo <path-or-url>]
#
# The commit's artifacts.json and versions.json are read from, in order: the
# --repo override (a local checkout or an https URL), a local checkout at
# ../mpv-build that contains the commit, else
# https://raw.githubusercontent.com/OpenMediaClient/mpv-build. A commit without those
# manifests is refused: it predates the unified repo and cannot be pinned by
# this script.
#
# The pin names a repository as well as a commit. The target repo is derived
# from the source actually used: a GitHub --repo URL names it directly, a
# local checkout is asked for its origin remote, and anything else falls back
# to OpenMediaClient/mpv-build. Rerunning with the same SHA is a no-op.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$ROOT"

usage() {
  echo "usage: scripts/set_native_revision.sh <full-40-char-commit-sha> [--repo <path-or-url>]" >&2
  exit 2
}

REVISION=""
REPO_ARG=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --repo)
      [ "$#" -ge 2 ] || usage
      REPO_ARG="$2"
      shift 2
      ;;
    --*)
      usage
      ;;
    *)
      [ -z "$REVISION" ] || usage
      REVISION="$1"
      shift
      ;;
  esac
done
[ -n "$REVISION" ] || usage

if [[ ! "$REVISION" =~ ^[0-9a-f]{40}$ ]]; then
  echo "error: '$REVISION' is not a full 40-character lowercase commit sha" >&2
  echo "hint:  git -C ../mpv-build rev-parse HEAD" >&2
  exit 2
fi

# ---- locate the commit's manifests ----------------------------------------

MANIFEST_DIR="$(mktemp -d "${TMPDIR:-/tmp}/set-native-revision.XXXXXX")"
trap 'rm -rf "$MANIFEST_DIR"' EXIT

local_has_commit() {
  git -C "$1" rev-parse --git-dir >/dev/null 2>&1 \
    && git -C "$1" cat-file -e "$REVISION^{commit}" 2>/dev/null
}

# Extract one manifest file from the resolved source into MANIFEST_DIR.
# A missing file means the commit predates the unified repo; refuse it.
fetch_manifest() {
  local name="$1"
  case "$SOURCE_KIND" in
    local)
      if ! git -C "$SOURCE" cat-file blob "$REVISION:$name" >"$MANIFEST_DIR/$name" 2>/dev/null; then
        echo "error: $REVISION has no $name in $SOURCE; not a unified mpv-build commit" >&2
        exit 1
      fi
      ;;
    remote)
      if ! curl -fsSL "$SOURCE/$REVISION/$name" -o "$MANIFEST_DIR/$name"; then
        echo "error: could not fetch $SOURCE/$REVISION/$name; not a unified mpv-build commit?" >&2
        exit 1
      fi
      ;;
  esac
}

# GitHub repo URLs serve files through raw.githubusercontent.com; anything
# else is taken as a base already serving <base>/<commit>/<file>.
remote_base() {
  local url="${1%/}"
  url="${url%.git}"
  case "$url" in
    https://github.com/*)
      echo "https://raw.githubusercontent.com/${url#https://github.com/}"
      ;;
    *)
      echo "$url"
      ;;
  esac
}

# owner/name from a GitHub remote URL (https, ssh, or raw form); empty when
# the URL does not name a GitHub repo.
github_slug() {
  local url="${1%/}"
  url="${url%.git}"
  case "$url" in
    https://github.com/*/*) url="${url#https://github.com/}" ;;
    https://raw.githubusercontent.com/*/*) url="${url#https://raw.githubusercontent.com/}" ;;
    ssh://git@github.com/*/*) url="${url#ssh://git@github.com/}" ;;
    git@github.com:*/*) url="${url#git@github.com:}" ;;
    *) return 0 ;;
  esac
  local owner="${url%%/*}" rest="${url#*/}"
  echo "$owner/${rest%%/*}"
}

CANONICAL_REPO="OpenMediaClient/mpv-build"
SOURCE_KIND=""
SOURCE=""
if [ -n "$REPO_ARG" ]; then
  case "$REPO_ARG" in
    http://*|https://*)
      SOURCE_KIND="remote"
      SOURCE="$(remote_base "$REPO_ARG")"
      ;;
    *)
      if [ ! -d "$REPO_ARG" ]; then
        echo "error: --repo '$REPO_ARG' is neither a directory nor an https URL" >&2
        exit 2
      fi
      if ! local_has_commit "$REPO_ARG"; then
        echo "error: $REPO_ARG does not contain commit $REVISION" >&2
        echo "hint:  git -C $REPO_ARG fetch" >&2
        exit 1
      fi
      SOURCE_KIND="local"
      SOURCE="$REPO_ARG"
      ;;
  esac
else
  if [ -d ../mpv-build ] && local_has_commit ../mpv-build; then
    SOURCE_KIND="local"
    SOURCE="../mpv-build"
  else
    SOURCE_KIND="remote"
    SOURCE="https://raw.githubusercontent.com/$CANONICAL_REPO"
  fi
fi

# The GitHub repo the pins will name, derived from the actual source used.
TARGET_REPO=""
case "$SOURCE_KIND" in
  local)
    TARGET_REPO="$(github_slug "$(git -C "$SOURCE" remote get-url origin 2>/dev/null || true)")"
    ;;
  remote)
    TARGET_REPO="$(github_slug "$SOURCE")"
    ;;
esac
[ -n "$TARGET_REPO" ] || TARGET_REPO="$CANONICAL_REPO"

echo "reading manifests for ${REVISION:0:12} from $SOURCE"
fetch_manifest artifacts.json
fetch_manifest versions.json

if [ ! -d android/gradle ]; then
  echo "error: missing android/gradle/ for dependency verification metadata" >&2
  exit 1
fi

MPV_BUILD_REVISION="$REVISION" MPV_BUILD_MANIFEST_DIR="$MANIFEST_DIR" MPV_BUILD_REPO="$TARGET_REPO" \
  python3 - <<'PY'
"""Validate both manifests before writing the native lock and Gradle metadata."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

revision = os.environ["MPV_BUILD_REVISION"]
manifest_dir = Path(os.environ["MPV_BUILD_MANIFEST_DIR"])
LOCK_PATH = "mpv-build.lock.json"
VERIFICATION_PATH = "android/gradle/verification-metadata.xml"
# artifacts.json's Android entry Plezy consumes; the group's per-ABI tarballs
# are the AAR's own inputs.
ANDROID_LIBRARY = "mpv-android"
LOCK_REPO = os.environ["MPV_BUILD_REPO"]
EXPECTED_GROUPS = ("android", "linux", "windows")
KEY_RE = re.compile(r"\A[0-9a-f]{12}\Z")
CHECKSUM_RE = re.compile(r"\A[0-9a-f]{64}\Z")

errors: list[str] = []
notes: list[str] = []
writes: list[tuple[str, str]] = []
unchanged: list[str] = []


def load_manifest(name: str, label: str) -> dict | None:
    try:
        payload = json.loads((manifest_dir / name).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        errors.append(f"{label} at {revision[:12]}: not valid JSON ({error})")
        return None
    if not isinstance(payload, dict):
        errors.append(f"{label} at {revision[:12]}: expected a JSON object")
        return None
    return payload


def android_aar(label: str, libraries: dict) -> dict[str, str] | None:
    """The lock's android entry, the mpv-android AAR; None with an error or a
    note recorded."""
    entry = libraries.get(ANDROID_LIBRARY)
    if entry is None:
        notes.append(
            f"note: android has not published {ANDROID_LIBRARY} at this commit; "
            f"omitted from {LOCK_PATH}"
        )
        return None
    label = f"{label}.libraries.{ANDROID_LIBRARY}"
    if not isinstance(entry, dict):
        errors.append(f"{label}: expected an object")
        return None
    key = entry.get("key")
    asset = entry.get("asset")
    checksum = entry.get("checksum")
    if not isinstance(key, str) or not KEY_RE.fullmatch(key):
        errors.append(f"{label}.key: {key!r} is not a 12-hex content key")
        return None
    # Gradle's Ivy pattern (android/app/build.gradle.kts) asks for exactly this name.
    if asset != f"{ANDROID_LIBRARY}-{key}.aar":
        errors.append(
            f"{label}.asset: {asset!r} is not {ANDROID_LIBRARY}-{key}.aar, "
            f"the file Gradle resolves"
        )
        return None
    if not isinstance(checksum, str) or not CHECKSUM_RE.fullmatch(checksum):
        errors.append(
            f"{label}.checksum: {checksum!r} is not a full lowercase SHA-256; "
            f"refusing an unverifiable pin"
        )
        return None
    return {"asset": asset, "checksum": checksum, "key": key}


def library_symbols(label: str, group: str, library: str, entry: dict) -> dict | None:
    """The library's per-variant debug-file zips, copied from its artifacts.json
    entry; None with an error or a note recorded. Libraries published before
    mpv-build shipped debug files carry no symbols map."""
    symbols = entry.get("symbols")
    if not symbols:
        notes.append(
            f"note: {group} library {library} publishes no debug symbols at this "
            f"commit; symbols omitted from {LOCK_PATH}"
        )
        return None
    label = f"{label}.symbols"
    if not isinstance(symbols, dict):
        errors.append(f"{label}: expected an object")
        return None
    copied: dict[str, dict[str, str]] = {}
    for variant in sorted(symbols):
        value = symbols[variant]
        asset = value.get("asset") if isinstance(value, dict) else None
        checksum = value.get("checksum") if isinstance(value, dict) else None
        if not isinstance(asset, str) or not asset:
            errors.append(f"{label}.{variant}.asset: missing")
            continue
        if not isinstance(checksum, str) or not CHECKSUM_RE.fullmatch(checksum):
            errors.append(
                f"{label}.{variant}.checksum: {checksum!r} is not a full lowercase "
                f"SHA-256; refusing an unverifiable pin"
            )
            continue
        copied[variant] = {"asset": asset, "checksum": checksum}
    return copied if len(copied) == len(symbols) else None


def release_of(label: str, group_base: object, located: list[dict]) -> str | None:
    """The one release every asset in located downloads from: each asset's own
    assetBase, else the group's legacy one. None with an error recorded when an
    asset has neither or the assets sit in several releases."""
    bases: list[str] = []
    for value in located:
        base = value.get("assetBase", group_base)
        if not isinstance(base, str) or not base:
            errors.append(f"{label}: an asset has no assetBase and its group none to fall back to")
            return None
        bases.append(base)
    distinct = sorted(set(bases))
    if len(distinct) != 1:
        errors.append(
            f"{label}: its assets download from {len(distinct)} releases "
            f"({', '.join(distinct)}); {LOCK_PATH} formatVersion 1 records one "
            f"assetBase per group; bump the lock format"
        )
        return None
    return distinct[0]


def build_lock() -> dict | None:
    """The lock for this commit, or None with errors recorded.

    Schema documented in this script's header comment. The versions.json read
    is a guard, not a data source: a commit without formatVersion 1 predates
    the unified repo, and pinning it would name artifacts that do not exist.
    """
    versions = load_manifest("versions.json", "versions.json")
    manifest = load_manifest("artifacts.json", "artifacts.json")
    if versions is None or manifest is None:
        return None
    if versions.get("formatVersion") != 1:
        errors.append(
            f"versions.json at {revision[:12]}: formatVersion is "
            f"{versions.get('formatVersion')!r}, expected 1"
        )
        return None
    if manifest.get("schema") != 2:
        errors.append(
            f"artifacts.json at {revision[:12]}: schema is "
            f"{manifest.get('schema')!r}, expected 2"
        )
        return None
    platforms = manifest.get("platforms")
    if not isinstance(platforms, dict):
        errors.append(f"artifacts.json at {revision[:12]}: no platforms object")
        return None

    artifacts: dict[str, dict] = {}
    for group in sorted(platforms):
        if group == "apple":
            continue  # Ignore frozen Apple entries in historical and current manifests.
        section = platforms[group]
        label = f"artifacts.json platforms.{group}"
        if not isinstance(section, dict):
            errors.append(f"{label}: expected an object")
            continue
        group_base = section.get("assetBase")
        libraries = section.get("libraries")
        if not isinstance(libraries, dict):
            errors.append(f"{label}.libraries: expected an object")
            continue
        if group == "android":
            aar = android_aar(label, libraries)
            if aar is None:
                continue
            entry = libraries[ANDROID_LIBRARY]
            label = f"{label}.libraries.{ANDROID_LIBRARY}"
            symbols = library_symbols(label, group, ANDROID_LIBRARY, entry)
            located = [entry] + (list(entry["symbols"].values()) if symbols is not None else [])
            asset_base = release_of(label, group_base, located)
            if asset_base is None:
                continue
            artifacts[group] = {"aar": aar, "assetBase": asset_base}
            if symbols is not None:
                artifacts[group]["symbols"] = symbols
            continue
        packaged = sorted(
            name
            for name, entry in libraries.items()
            if isinstance(entry, dict) and "prebuilt" not in entry and "asset" in entry
        )
        for name in packaged:
            notes.append(
                f"note: {group} library {name} is a packaged artifact, not "
                f"per-variant native trees; omitted from {LOCK_PATH}"
            )
        libraries = {name: entry for name, entry in libraries.items() if name not in packaged}
        if not libraries:
            notes.append(
                f"note: {group} has published no libraries at this commit; "
                f"omitted from {LOCK_PATH}"
            )
            continue
        if len(libraries) != 1:
            errors.append(
                f"{label}: {LOCK_PATH} formatVersion 1 records exactly one "
                f"library per group, found {sorted(libraries)}; bump the lock format"
            )
            continue
        ((library, entry),) = libraries.items()
        label = f"{label}.libraries.{library}"
        if not isinstance(entry, dict):
            errors.append(f"{label}: expected an object")
            continue
        key = entry.get("key")
        if not isinstance(key, str) or not KEY_RE.fullmatch(key):
            errors.append(f"{label}.key: {key!r} is not a 12-hex content key")
            continue
        prebuilt = entry.get("prebuilt")
        if not isinstance(prebuilt, dict) or not prebuilt:
            errors.append(f"{label}.prebuilt: no per-variant assets recorded")
            continue
        assets: dict[str, dict[str, str]] = {}
        for variant in sorted(prebuilt):
            value = prebuilt[variant]
            if not isinstance(value, dict):
                errors.append(
                    f"{label}.prebuilt.{variant}: {value!r} carries no checksum; "
                    f"refusing an unverifiable pin"
                )
                continue
            asset = value.get("asset")
            checksum = value.get("checksum")
            if not isinstance(asset, str) or not asset:
                errors.append(f"{label}.prebuilt.{variant}.asset: missing")
                continue
            if not isinstance(checksum, str) or not CHECKSUM_RE.fullmatch(checksum):
                errors.append(
                    f"{label}.prebuilt.{variant}.checksum: {checksum!r} is not a "
                    f"full lowercase SHA-256"
                )
                continue
            assets[variant] = {"asset": asset, "checksum": checksum}
        if len(assets) != len(prebuilt):
            continue
        symbols = library_symbols(label, group, library, entry)
        located = list(prebuilt.values()) + (list(entry["symbols"].values()) if symbols is not None else [])
        asset_base = release_of(label, group_base, located)
        if asset_base is None:
            continue
        artifacts[group] = {"assetBase": asset_base, "assets": assets, "key": key}
        if symbols is not None:
            artifacts[group]["symbols"] = symbols

    for group in EXPECTED_GROUPS:
        if group not in artifacts and group not in platforms:
            notes.append(
                f"note: no {group} artifacts published at this commit; "
                f"omitted from {LOCK_PATH}"
            )

    lock = {
        "artifacts": artifacts,
        "commit": revision,
        "formatVersion": 1,
        "repo": LOCK_REPO,
    }
    return lock


def verification_metadata(aar: dict[str, str] | None) -> str:
    """Gradle's dependency verification for the AAR the lock names; every other
    group stays trusted, as without the file."""
    component = "" if aar is None else f"""
      <component group="edde746" name="{ANDROID_LIBRARY}" version="{aar['key']}">
         <artifact name="{aar['asset']}">
            <sha256 value="{aar['checksum']}" origin="{LOCK_PATH}"/>
         </artifact>
      </component>"""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!-- Written by scripts/set_native_revision.sh with mpv-build.lock.json: the mpv-android AAR's sha256, checked by Gradle
     wherever it resolves the AAR. Every other group is trusted. -->
<verification-metadata xmlns="https://schema.gradle.org/dependency-verification" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:schemaLocation="https://schema.gradle.org/dependency-verification https://schema.gradle.org/dependency-verification/dependency-verification-1.3.xsd">
   <configuration>
      <verify-metadata>true</verify-metadata>
      <verify-signatures>false</verify-signatures>
      <trusted-artifacts>
         <trust group="^(?!edde746$).*$" regex="true"/>
      </trusted-artifacts>
   </configuration>
   <components>{component}
   </components>
</verification-metadata>
"""


def stage(path: str, content: str) -> None:
    """Queue a whole-file write unless the file already holds content."""
    try:
        existing = Path(path).read_text(encoding="utf-8")
    except OSError:
        existing = None
    if content == existing:
        unchanged.append(path)
    else:
        writes.append((path, content))


lock = build_lock()
if lock is not None:
    stage(LOCK_PATH, json.dumps(lock, indent=2, sort_keys=True) + "\n")
    stage(VERIFICATION_PATH, verification_metadata(lock["artifacts"].get("android", {}).get("aar")))

if errors:
    for error in errors:
        print(f"error: {error}", file=sys.stderr)
    sys.exit(1)

for path, content in writes:
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(content)
    print(f"  updated    {path}")
for path in unchanged:
    print(f"  unchanged  {path}")
for note in notes:
    print(note)

short = f"{LOCK_REPO}@{revision[:12]}"
if writes:
    print(f"\nNative pin moved to {short} ({len(writes)} file(s) rewritten, {len(unchanged)} already correct).")
else:
    print(f"\nNative pin was already at {short}; nothing to do.")
PY
