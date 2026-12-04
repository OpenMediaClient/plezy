import gzip
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[2]
APP_ID = "io.github.openmediaclient.plezy"
VERSION = "8.2.1"
SUMMARY = "Resume playback at 100%."
DETAIL = "Show the literal %{version} in diagnostics."
NOTES = f"## Playback\n\n- {SUMMARY}\n- Show the literal `%{{version}}` in diagnostics.\n"
METAINFO = f"usr/share/metainfo/{APP_ID}.metainfo.xml"


class NativePackageChangelogsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.packaging = self.root / "linux/packaging"
        shutil.copytree(ROOT / "linux/packaging", self.packaging, ignore=shutil.ignore_patterns("icons", "__pycache__"))
        for name in ("assets/plezy.png", "scripts/pubspec_version.py", "LICENSE"):
            destination = self.root / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, destination)
        (self.root / "pubspec.yaml").write_text(f"version: {VERSION}+31\n", encoding="utf-8")
        self.notes = self.root / "notes.md"
        self.notes.write_text(NOTES, encoding="utf-8")
        self.bundle = self.root / "bundle"
        (self.bundle / "lib").mkdir(parents=True)
        (self.bundle / "lib/libmpv.so.2").touch()
        (self.bundle / "plezy").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self.output = self.root / "packages"
        self.output.mkdir()

    def run_command(self, *args, **kwargs) -> bytes:
        result = subprocess.run(args, cwd=self.root, capture_output=True, **kwargs)
        self.assertEqual(0, result.returncode, (result.stdout + result.stderr).decode(errors="replace"))
        return result.stdout

    def build(self, *formats, **env) -> None:
        self.run_command(
            sys.executable, str(self.packaging / "build-packages.py"), "--release-notes", str(self.notes),
            *(arg for fmt in formats for arg in ("--format", fmt)),
            env={**os.environ, "BUILD_DIR": str(self.bundle), "OUTPUT_DIR": str(self.output),
                 "ARCH_SUFFIX": "x64", "PLEZY_SKIP_HOST_DEP_CHECK": "1", **env},
        )

    def assert_appstream_notes(self, data: bytes) -> None:
        release = ET.fromstring(data).find(f"releases/release[@version='{VERSION}']")
        self.assertIsNotNone(release)
        self.assertEqual(["Playback", SUMMARY, DETAIL], [p.text for p in release.findall("description/p")])

    @unittest.skipUnless(all(shutil.which(tool) for tool in ("fpm", "dpkg-deb", "bsdtar", "cmark")),
                         "DEB and Arch packaging tools required")
    def test_deb_and_arch_include_release_notes(self) -> None:
        self.build("deb", "pacman")
        with self.subTest(format="deb"):
            deb = self.output / "plezy-linux-x64.deb"
            deb_root = self.root / "deb"
            self.run_command("dpkg-deb", "-x", str(deb), str(deb_root))
            self.assert_appstream_notes((deb_root / METAINFO).read_bytes())
            changelog = deb_root / f"usr/share/doc/{APP_ID}/changelog.gz"
            self.assertEqual(NOTES, gzip.decompress(changelog.read_bytes()).decode())

        with self.subTest(format="pacman"):
            arch = str(self.output / "plezy-linux-x64.pkg.tar.zst")
            self.assert_appstream_notes(self.run_command("bsdtar", "-xOf", arch, METAINFO))
            self.assertEqual(NOTES, self.run_command("bsdtar", "-xOf", arch, ".CHANGELOG").decode())

    @unittest.skipUnless(all(shutil.which(tool) for tool in ("rpmbuild", "rpmsign", "rpm2cpio", "cpio", "gpg", "cmark")),
                         "RPM packaging tools required")
    def test_signed_rpm_includes_release_notes(self) -> None:
        keyring = self.root / "keys"
        keyring.mkdir(mode=0o700)
        gpg = ("gpg", "--homedir", str(keyring), "--batch")
        self.addCleanup(subprocess.run, ["gpgconf", "--homedir", str(keyring), "--kill", "gpg-agent"])
        self.run_command(*gpg, "--pinentry-mode", "loopback", "--passphrase", "", "--quick-generate-key",
                         "Plezy Package Test <rpm-test@example.invalid>", "rsa2048", "sign", "0")
        public_key = self.root / "public.asc"
        public_key.write_bytes(self.run_command(*gpg, "--armor", "--export"))
        self.build("rpm", PLEZY_RPM_PUBLIC_KEY=str(public_key),
                   PLEZY_RPM_SIGNING_KEY=self.run_command(*gpg, "--armor", "--export-secret-keys").decode())
        rpm = str(self.output / "plezy-linux-x64.rpm")
        changelog = self.run_command("rpm", "-qp", "--nosignature", "--changelog", rpm).decode()
        self.assertIn(f" - {VERSION}-1\n", changelog)
        self.assertIn(SUMMARY, changelog)
        self.assertIn(DETAIL, changelog)
        self.assert_appstream_notes(self.run_command("cpio", "--quiet", "-i", "--to-stdout", "./" + METAINFO,
                                                     input=self.run_command("rpm2cpio", rpm)))


if __name__ == "__main__":
    unittest.main()
