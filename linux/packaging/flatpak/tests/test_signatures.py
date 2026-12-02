from pathlib import Path
from functools import partial
import gzip
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
import unittest


PACKAGING = Path(__file__).resolve().parents[1]
APP_ID = "io.github.openmediaclient.plezy"


class RepositoryHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, missing_paths, **kwargs):
        self.missing_paths = missing_paths
        super().__init__(*args, **kwargs)

    def do_GET(self):
        if self.headers.get("User-Agent", "").startswith("Python-urllib/"):
            self.send_error(403)
            return
        super().do_GET()

    def log_message(self, format, *args):
        pass

    def log_request(self, code="-", size="-"):
        if code == 404:
            self.missing_paths.append(self.path)


@unittest.skipUnless(all(shutil.which(tool) for tool in ("gpg", "gpgconf", "flatpak", "ostree")), "Flatpak signing tools required")
class BundleSignatureTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="fp-sign-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.tools = self.root / "tools"
        self.tools.mkdir()
        for pattern in ("*.py", "*.sh"):
            for path in PACKAGING.glob(pattern):
                shutil.copyfile(path, self.tools / path.name)
        self.home = self.root / "gpg"
        self.home.mkdir(mode=0o700)
        self.env = {**os.environ, "TMPDIR": str(self.root)}
        self.addCleanup(self.command, "gpgconf", "--homedir", self.home, "--kill", "gpg-agent")
        self.gpg = ("gpg", "--homedir", self.home, "--batch")
        self.command(*self.gpg, "--pinentry-mode", "loopback", "--passphrase", "",
                     "--quick-generate-key", "Plezy fixture signing key", "rsa2048", "sign", "0")
        (self.tools / "plezy-flatpak.gpg").write_bytes(self.command(*self.gpg, "--export").stdout)
        self.bundles = self.root / "bundles"
        self.bundles.mkdir()

    def command(self, *args, check=True):
        result = subprocess.run(args, capture_output=True, env=self.env)
        if check:
            self.assertEqual(result.returncode, 0, result.stderr.decode())
        return result

    def bundle(self, suffix, arch, *, signed, origin=True, key=True, catalogue=True):
        tree = self.root / arch
        (tree / "files").mkdir(parents=True)
        executable = tree / "files/bin/plezy"
        executable.parent.mkdir()
        executable.write_text(f"#!/bin/sh\necho {arch}\n")
        executable.chmod(0o755)
        (tree / "metadata").write_text(
            f"[Application]\nname={APP_ID}\nruntime=org.freedesktop.Platform/{arch}/25.08\n"
            f"sdk=org.freedesktop.Sdk/{arch}/25.08\n", encoding="utf-8",
        )
        metadata = (PACKAGING / f"{APP_ID}.metainfo.xml").read_text(encoding="utf-8").split("\n", 1)[1]
        metadata = metadata.replace(
            "</component>", '<releases><release version="3.0.0" date="2026-12-01">'
            '<description><p>Final notes</p></description></release></releases></component>',
        )
        metainfo = tree / f"files/share/metainfo/{APP_ID}.metainfo.xml"
        metainfo.parent.mkdir(parents=True)
        metainfo.write_text(metadata, encoding="utf-8")
        icon = tree / f"files/share/icons/hicolor/256x256/apps/{APP_ID}.png"
        icon.parent.mkdir(parents=True)
        shutil.copyfile(PACKAGING.parents[2] / "android/app/src/main/res/mipmap-xxxhdpi/ic_launcher.png", icon)
        if catalogue:
            compiled = tree / f"files/share/app-info/xmls/{APP_ID}.xml.gz"
            compiled.parent.mkdir(parents=True)
            icons = '<icon type="remote" width="256" height="256">https://plezy.starlitluna.com/flatpak/plezy.png</icon>'
            for size in (64, 128):
                cache = tree / f"files/share/app-info/icons/flatpak/{size}x{size}/{APP_ID}.png"
                cache.parent.mkdir(parents=True)
                shutil.copyfile(icon, cache)
                icons += f'<icon type="cached" width="{size}" height="{size}">{APP_ID}.png</icon>'
            compiled.write_bytes(gzip.compress(f'<components>{metadata.replace("</component>", icons + "</component>")}</components>'.encode()))
        self.command("flatpak", "build-finish", tree)
        signing = ["--gpg-sign=Plezy fixture signing key", f"--gpg-homedir={self.home}"] if signed else []
        repo = self.root / f"repo-{suffix}"
        self.command("flatpak", "build-export", f"--arch={arch}", *signing, repo, tree, "master")
        remote = ["--repo-url=https://plezy.starlitluna.com/flatpak/"] if origin else []
        if key:
            remote.append(f"--gpg-keys={self.tools / 'plezy-flatpak.gpg'}")
        self.command("flatpak", "build-bundle", f"--arch={arch}", *remote, repo,
                     self.bundles / f"plezy-linux-{suffix}.flatpak", APP_ID, "master")
        return self.command("ostree", f"--repo={repo}", "rev-parse", f"app/{APP_ID}/{arch}/master").stdout

    def test_unsigned_arm64_asset_fails_even_when_x64_is_signed(self):
        self.bundle("x64", "x86_64", signed=True)
        self.bundle("arm64", "aarch64", signed=False)

        result = self.command(sys.executable, self.tools / "verify-bundles.py", self.bundles, check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"plezy-linux-arm64.flatpak", result.stderr)
        self.assertIn(b"no signatures found", result.stderr)

    def test_signed_bundle_without_the_update_origin_is_rejected(self):
        self.bundle("x64", "x86_64", signed=True)
        self.bundle("arm64", "aarch64", signed=True, origin=False)

        result = self.command(sys.executable, self.tools / "verify-bundles.py", self.bundles, check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"plezy-linux-arm64.flatpak", result.stderr)
        self.assertIn(b"update URL", result.stderr)

    def test_signed_bundle_without_the_embedded_update_key_is_rejected(self):
        self.bundle("x64", "x86_64", signed=True)
        self.bundle("arm64", "aarch64", signed=True, key=False)

        result = self.command(sys.executable, self.tools / "verify-bundles.py", self.bundles, check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"plezy-linux-arm64.flatpak", result.stderr)
        self.assertIn(b"public key", result.stderr)

    def test_signing_command_gets_a_temporary_keyring_without_the_secret(self):
        secret = self.command(*self.gpg, "--armor", "--export-secret-keys").stdout.decode()
        self.env["FLATPAK_GPG_PRIVATE_KEY"] = secret
        see_keyring = (
            "import os, sys; from pathlib import Path; "
            "assert 'FLATPAK_GPG_PRIVATE_KEY' not in os.environ; "
            "home = Path(sys.argv[sys.argv.index('--gpg-homedir') + 1]); "
            "assert home.is_dir(); print(home)"
        )

        result = self.command("bash", self.tools / "with-signing-key.sh", sys.executable, "-c", see_keyring, check=False)

        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertFalse(Path(result.stdout.decode().strip()).exists())

    def test_publisher_preserves_the_signed_commits_in_both_release_assets(self):
        expected = {
            arch: self.bundle(suffix, arch, signed=True)
            for suffix, arch in (("x64", "x86_64"), ("arm64", "aarch64"))
        }
        result, published = self.publish_bundles()

        self.assertEqual(result.returncode, 0, result.stderr.decode())
        for arch, commit in expected.items():
            self.assertEqual(self.command("ostree", f"--repo={published}", "rev-parse", f"app/{APP_ID}/{arch}/master").stdout, commit)
        self.assertTrue((published / "summary.sig").is_file())

    def test_publisher_rejects_signed_arm64_bundle_without_compiled_appstream(self):
        self.bundle("x64", "x86_64", signed=True)
        self.bundle("arm64", "aarch64", signed=True, catalogue=False)

        result, published = self.publish_bundles()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"plezy-linux-arm64.flatpak", result.stderr)
        self.assertIn(b"AppStream", result.stderr)
        self.assertFalse((published / "summary.sig").exists())

    def test_public_verifier_requires_current_metadata_and_application_payloads(self):
        self.bundle("x64", "x86_64", signed=True)
        self.bundle("arm64", "aarch64", signed=True)
        result, published = self.publish_bundles()
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        served = shutil.copytree(published, self.root / "served")
        entry = self.command("ostree", f"--repo={published}", "ls", "--checksum",
                             f"app/{APP_ID}/aarch64/master", "/files/bin/plezy").stdout.decode()
        checksum = entry.split()[-2]
        payload = f"objects/{checksum[:2]}/{checksum[2:]}.filez"

        missing_paths = []
        handler = partial(RepositoryHandler, directory=served, missing_paths=missing_paths)
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                verify = (sys.executable, self.tools / "verify-public-repo.py", published,
                          "--url", f"http://127.0.0.1:{server.server_port}/")
                self.command(*verify)
                with self.subTest("missing ARM64 payload"):
                    (served / payload).unlink()
                    missing = self.command(*verify, check=False)
                    shutil.copyfile(published / payload, served / payload)
                    self.assertNotEqual(missing.returncode, 0)
                    self.assertIn(f"/{payload}", missing_paths)
                with self.subTest("stale summary index"):
                    (served / "summary.idx").write_bytes(b"stale index")
                    stale = self.command(*verify, check=False)
                    self.assertNotEqual(stale.returncode, 0)
                    self.assertIn(b"summary.idx", stale.stderr)
            finally:
                server.shutdown()
                thread.join()

    def publish_bundles(self):
        release = self.root / "release.json"
        release.write_text(json.dumps({
            "tag_name": "3.0.0", "draft": True, "prerelease": False,
            "published_at": None, "body": "**Final** [notes](https://example.com/notes)",
            "assets": [{"name": item.name, "digest": "sha256:" + hashlib.sha256(item.read_bytes()).hexdigest()}
                       for item in self.bundles.iterdir()],
        }), encoding="utf-8")
        published = self.root / "published"

        result = self.command(
            sys.executable, self.tools / "publish-repo.py", "--release", release,
            "--bundles", self.bundles, "--output", published, "--gpg-sign", "Plezy fixture signing key",
            "--gpg-homedir", self.home, check=False,
        )

        return result, published
