#!/usr/bin/env python3
"""Package a fully resolved Linux release bundle.

Requires native flatpak/flatpak-builder tools, cmark, ImageMagick and the target
Platform/SDK in the user installation. Cross-architecture builds also require
a binfmt interpreter for that SDK. The input is the same tree shipped in the
tarball, not a bare `flutter build linux` output. The build uses no network.
"""

import argparse
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

from flatpak.config import APP_ID, ARCHITECTURES, BRANCH, HOMEPAGE, ICON_URL, PUBLIC_KEY, REPOSITORY_URL, RUNTIME_REPO
from flatpak.metadata import note_paragraphs

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
from pubspec_version import parse_pubspec_version

FLATPAK_DIR = SCRIPT_DIR / "flatpak"


def add_release(releases, version, date, notes):
    release = ET.SubElement(releases, "release", version=version, date=date)
    if notes:
        ET.SubElement(release, "url", type="details").text = f"{HOMEPAGE}/releases/tag/{version}"
        description = ET.SubElement(release, "description")
        for paragraph in note_paragraphs(notes):
            ET.SubElement(description, "p").text = paragraph


def add_remote_icon(component):
    icon = component.find("icon[@type='remote']")
    if icon is None:
        icon = ET.SubElement(component, "icon", type="remote", width="256", height="256")
    icon.text = ICON_URL


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--arch", required=True, choices=ARCHITECTURES)
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT)
    parser.add_argument("--release-notes", type=Path)
    parser.add_argument("--release-history", type=Path)
    parser.add_argument("--gpg-sign", help="sign the app commit and embed the Plezy update remote")
    parser.add_argument("--gpg-homedir", type=Path)
    args = parser.parse_args()
    if bool(args.gpg_sign) != bool(args.gpg_homedir):
        parser.error("--gpg-sign and --gpg-homedir must be used together")
    notes = args.release_notes.read_text(encoding="utf-8").strip() if args.release_notes else ""
    if args.gpg_sign and not notes:
        parser.error("a signed release bundle requires finalized --release-notes")
    bundle = args.bundle.resolve()
    architecture, machine = ARCHITECTURES[args.arch]
    for required in ("plezy", "plezy.sh", "lib/libflutter_linux_gtk.so", "lib/libapp.so", "data/icudtl.dat"):
        if not (bundle / required).is_file():
            parser.error(f"Incomplete release bundle: missing {bundle / required}")
    if not list((bundle / "lib").glob("libmpv.so*")):
        parser.error("Release bundle must include the pinned libmpv")
    with (bundle / "plezy").open("rb") as executable:
        header = executable.read(20)
    if len(header) != 20 or header[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<H", header, 18)[0] != machine:
        parser.error(f"Bundle executable is not a little-endian 64-bit {architecture} ELF")
    image_tool = shutil.which("magick") or shutil.which("convert")
    if image_tool is None:
        parser.error("ImageMagick is required to produce the 512px application icon")

    version, _ = parse_pubspec_version((PROJECT_ROOT / "pubspec.yaml").read_text())
    version = version.split("+", 1)[0]
    args.output.mkdir(parents=True, exist_ok=True)
    output = args.output.resolve() / f"plezy-linux-{args.arch}.flatpak"
    template = FLATPAK_DIR
    manifest = json.loads((template / f"{APP_ID}.json").read_text())
    signing = []
    remote = []
    if args.gpg_sign:
        signing = [f"--gpg-sign={args.gpg_sign}", f"--gpg-homedir={args.gpg_homedir.resolve()}"]
        remote = [f"--repo-url={REPOSITORY_URL}", f"--gpg-keys={PUBLIC_KEY}"]

    with tempfile.TemporaryDirectory(prefix="plezy-flatpak-") as temporary:
        stage = Path(temporary)
        for name in ("plezy", "relocate-caches.py"):
            shutil.copy2(template / name, stage / name)
        shutil.copy2(SCRIPT_DIR / f"{APP_ID}.desktop", stage)
        metadata = ET.parse(template / f"{APP_ID}.metainfo.xml")
        component = metadata.getroot()
        releases = ET.SubElement(component, "releases")
        add_release(releases, version, datetime.now(timezone.utc).date().isoformat(), notes)
        if args.release_history:
            current = tuple(map(int, version.split(".")))
            history = {}
            for entry in json.loads(args.release_history.read_text(encoding="utf-8")):
                tag = entry["tag_name"]
                if entry["draft"] or entry["prerelease"] or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", tag):
                    continue
                previous = tuple(map(int, tag.split(".")))
                if previous < current:
                    history[previous] = entry
            for previous in sorted(history, reverse=True)[:9]:
                entry = history[previous]
                date = datetime.fromisoformat(entry["published_at"]).date().isoformat()
                add_release(releases, entry["tag_name"], date, entry.get("body") or entry.get("body_text") or "")
        metadata.write(stage / f"{APP_ID}.metainfo.xml", encoding="utf-8", xml_declaration=True)
        for size in (64, 128, 256, 512):
            icon = stage / f"icons/hicolor/{size}x{size}/apps/{APP_ID}.png"
            icon.parent.mkdir(parents=True)
            subprocess.run([image_tool, str(PROJECT_ROOT / "assets/plezy.png"), "-resize", f"{size}x{size}",
                            str(icon)], check=True)
        manifest["modules"][0]["sources"][0]["path"] = str(bundle)
        manifest_path = stage / f"{APP_ID}.json"
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
        builder = ["flatpak-builder", "--user", "--disable-rofiles-fuse",
                   f"--arch={architecture}", f"--state-dir={stage / 'state'}"]
        build = [str(stage / "build"), str(manifest_path)]
        repo = f"--repo={stage / 'repo'}"
        if signing:
            subprocess.run([*builder, "--force-clean", *build], check=True, cwd=stage)
            catalogue = stage / "build/files/share/app-info/xmls" / f"{APP_ID}.xml.gz"
            compiled = ET.fromstring(gzip.decompress(catalogue.read_bytes()))
            component = compiled.find(f"component[id='{APP_ID}']")
            if component is None or component.find("releases/release/description/p") is None:
                raise ValueError(f"Missing Plezy changelog in compiled AppStream catalogue: {catalogue}")
            add_remote_icon(component)
            catalogue.write_bytes(gzip.compress(ET.tostring(compiled, encoding="utf-8", xml_declaration=True), mtime=0))
            subprocess.run([*builder, "--export-only", repo, *signing, *build], check=True, cwd=stage)
        else:
            subprocess.run([*builder, "--force-clean", repo, *build], check=True, cwd=stage)
        # Publish the file only after flatpak has successfully written the bundle.
        artifact = stage / output.name
        subprocess.run([
            "flatpak", "build-bundle", f"--arch={architecture}",
            f"--runtime-repo={RUNTIME_REPO}", *remote,
            str(stage / "repo"), str(artifact), APP_ID, BRANCH,
        ], check=True)
        shutil.move(artifact, output)
    print(f"Created: {output}")


if __name__ == "__main__":
    main()
