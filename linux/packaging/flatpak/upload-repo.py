#!/usr/bin/env python3
"""Upload the signed OSTree repository within the R2 storage allowance."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time


MAX_BUCKET_BYTES = 10_000_000_000
PRUNE_THRESHOLD_BYTES = 1_000_000_000
PRUNE_GRACE_SECONDS = 7 * 24 * 60 * 60
PRUNE_STATE = "flatpak-prune.json"
SINGLE_UPLOAD_BYTES = 4 * 1024**3
SINGLE_UPLOAD = ["--s3-upload-cutoff", "4G"]
CONTENT_PREFIXES = ("objects/", "summaries/")


def read_prune_state(state_url):
    state = json.loads(subprocess.check_output(["rclone", "cat", state_url]))
    if not isinstance(state, dict) or any(
        not path.startswith(CONTENT_PREFIXES)
        or any(char in path for char in "\n\r\0")
        or any(part in ("", ".", "..") for part in path.split("/"))
        or type(timestamp) is not int or timestamp < 0
        for path, timestamp in state.items()
    ):
        raise ValueError("R2 Flatpak prune state is invalid")
    return state


def write_prune_state(state_url, state):
    payload = encode_prune_state(state)
    subprocess.run([
        "rclone", "rcat", state_url, "--size", str(len(payload)), *SINGLE_UPLOAD,
        "--header-upload", "Cache-Control: no-store",
    ], input=payload, check=True)


def encode_prune_state(state):
    return json.dumps(state, separators=(",", ":"), sort_keys=True).encode()


def unchanged_content(repository, destination, candidates):
    if not candidates:
        return set()
    listing = subprocess.run([
        "rclone", "lsjson", "--recursive", "--fast-list", "--files-only", "--no-modtime", "--no-mimetype",
        "--hash-type", "MD5", "--files-from-raw", "-", destination,
    ], input="\n".join(sorted(candidates)) + "\n", capture_output=True, text=True, check=True)
    unchanged = set()
    for entry in json.loads(listing.stdout):
        path = entry["Path"]
        hashes = {name.lower(): value for name, value in (entry.get("Hashes") or {}).items()}
        checksum = hashes.get("md5")
        if path in candidates and checksum:
            with (repository / path).open("rb") as stream:
                if hashlib.file_digest(stream, "md5").hexdigest() == checksum:
                    unchanged.add(path)
    return unchanged


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", type=Path)
    parser.add_argument("bucket", help="rclone remote and bucket, without an object prefix")
    args = parser.parse_args()
    repository = args.repository
    bucket = args.bucket.rstrip("/")
    destination = f"{bucket}/flatpak"
    state_url = f"{bucket}/{PRUNE_STATE}"

    files = {
        path.relative_to(repository).as_posix(): path.stat().st_size
        for path in repository.rglob("*")
        if path.is_file() and path != repository / ".lock"
    }
    content = {path for path in files if path.startswith(CONTENT_PREFIXES)}
    if "summary" not in files or not any(path.startswith("objects/") for path in content):
        parser.error("the generated repository must have a summary and OSTree objects")

    listing = json.loads(subprocess.check_output([
        "rclone", "lsjson", "--recursive", "--fast-list", "--files-only", "--no-modtime", "--no-mimetype", bucket,
    ]))
    existing = {entry["Path"]: entry["Size"] for entry in listing}
    if any(size < 0 for size in existing.values()):
        parser.error("R2 returned an unknown object size")

    state = read_prune_state(state_url) if PRUNE_STATE in existing else {}
    remote_content = {
        path.removeprefix("flatpak/"): size for path, size in existing.items()
        if path.startswith("flatpak/") and path.removeprefix("flatpak/").startswith(CONTENT_PREFIXES)
    }
    obsolete = remote_content.keys() - content
    bucket_bytes = sum(existing.values())
    now = int(time.time())
    tracked_obsolete = obsolete & state.keys()
    expired = set()
    if bucket_bytes >= PRUNE_THRESHOLD_BYTES:
        expired = {path for path in tracked_obsolete if now - state[path] >= PRUNE_GRACE_SECONDS}
    retained = {path: state[path] for path in tracked_obsolete - expired}
    next_state = {path: retained.get(path, now) for path in obsolete - expired}

    candidates = {path for path in content if files[path] == remote_content.get(path)}
    unchanged = unchanged_content(repository, destination, candidates)
    # Reserve space for replacements and any state upload as well as new objects.
    peak_bytes = bucket_bytes - sum(remote_content[path] for path in expired)
    peak_bytes += len(encode_prune_state(next_state)) if next_state != state else 0
    for path, size in files.items():
        if path in unchanged:
            continue
        if size >= SINGLE_UPLOAD_BYTES:
            parser.error(f"{path} is too large for a single R2 upload")
        peak_bytes += size
    if peak_bytes >= MAX_BUCKET_BYTES:
        parser.error(f"publication would reach {peak_bytes:,} bytes. The R2 bucket must stay under 10 GB")

    if expired:
        print(f"Removing {len(expired)} obsolete Flatpak files from R2", flush=True)
        subprocess.run([
            "rclone", "delete", destination, "--files-from-raw", "-",
        ], input="\n".join(sorted(expired)) + "\n", text=True, check=True)

    # Clear reactivated entries before publishing any metadata that can reference them.
    if content & state.keys():
        write_prune_state(state_url, retained)
        state = retained

    # Single uploads keep unfinished multipart parts out of the bucket accounting.
    copy = ["rclone", "copy", *SINGLE_UPLOAD]
    changed_content = content - unchanged
    if changed_content:
        subprocess.run([
            *copy, str(repository), destination, "--ignore-times", "--files-from-raw", "-", "--fast-list",
            "--header-upload", "Cache-Control: public, max-age=31536000, immutable",
        ], input="\n".join(sorted(changed_content)) + "\n", text=True, check=True)
    subprocess.run([
        *copy, str(repository), destination, "--checksum",
        "--exclude", "/objects/**", "--exclude", "/summaries/**", "--exclude", "/summary*", "--exclude", "/.lock",
        "--header-upload", "Cache-Control: no-cache",
    ], check=True)
    subprocess.run([
        *copy, str(repository), destination, "--checksum", "--include", "/summary*",
        "--header-upload", "Cache-Control: no-cache",
    ], check=True)

    # Start the grace period after publishing the summary, including any objects left by a failed run.
    if next_state != state:
        published_at = int(time.time())
        write_prune_state(state_url, {path: retained.get(path, published_at) for path in next_state})


if __name__ == "__main__":
    main()
