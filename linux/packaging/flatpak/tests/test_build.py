import gzip
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET


PACKAGING = Path(__file__).resolve().parents[2]
APP_ID = "io.github.openmediaclient.plezy"


class FlatpakBuildTest(unittest.TestCase):
    def test_standalone_release_bundle_receives_the_finalized_changelog(self):
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            bundle = work / "bundle"
            (bundle / "lib").mkdir(parents=True)
            (bundle / "data").mkdir()
            (bundle / "plezy").write_bytes(b"\x7fELF\x02\x01" + bytes(12) + b"\x3e\x00")
            for name in ("plezy.sh", "lib/libflutter_linux_gtk.so", "lib/libapp.so", "lib/libmpv.so", "data/icudtl.dat"):
                (bundle / name).touch()
            notes = work / "notes.md"
            notes.write_text(
                "## Playback\n\nImproved **playback** & [subtitles](https://example.com/subtitles).\n",
                encoding="utf-8",
            )
            tools = work / "bin"
            tools.mkdir()
            external_tools = {
                "magick": 'touch "${@: -1}"',
                # At this boundary, Builder normally composes and exports the supplied files.
                "flatpak-builder": f'''repo_path=""
for argument in "$@"; do [[ $argument != --repo=* ]] || repo_path=${{argument#--repo=}}; done
catalogue=build/files/share/app-info/xmls/{APP_ID}.xml.gz
if [[ -n $repo_path ]]; then
    mkdir -p "$repo_path"
    cp "$catalogue" "$repo_path/appdata.gz"
else
    mkdir -p "$(dirname "$catalogue")"
    {{ printf '<components>'; sed '/^<?xml/d' {APP_ID}.metainfo.xml; printf '</components>'; }} | gzip > "$catalogue"
fi''',
                "flatpak": 'cp "${@: -4:1}/appdata.gz" "${@: -3:1}"',
            }
            for name, command in external_tools.items():
                path = tools / name
                path.write_text(f"#!/usr/bin/env bash\nset -eu\n{command}\n", encoding="utf-8")
                path.chmod(0o755)

            result = subprocess.run([
                sys.executable, str(PACKAGING / "build-flatpak.py"), "--bundle", str(bundle), "--arch", "x64",
                "--output", str(work), "--release-notes", str(notes), "--gpg-sign", "fixture", "--gpg-homedir", str(work),
            ], capture_output=True, text=True, env={**os.environ, "PATH": f"{tools}:{os.environ['PATH']}"})

            self.assertEqual(result.returncode, 0, result.stderr)
            component = ET.fromstring(gzip.decompress((work / "plezy-linux-x64.flatpak").read_bytes())).find("component")
            self.assertEqual(
                [paragraph.text for paragraph in component.findall("releases/release/description/p")],
                ["Playback", "Improved playback & subtitles."],
            )
            self.assertEqual(component.findtext("icon[@type='remote']"),
                             "https://plezy.starlitluna.com/flatpak/plezy.png")
