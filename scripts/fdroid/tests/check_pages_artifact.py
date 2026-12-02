import json
import os
import runpy
import shlex
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urljoin

from scripts.fdroid.site_config import PROJECT_DIR, REPOSITORY_URL, SITE_URL


class PageAssets(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links = []
        self.images = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "a" and attributes.get("href"):
            self.links.append(attributes["href"])
        if tag == "img" and attributes.get("src"):
            self.images.append(attributes["src"])


class PagesArtifactTest(unittest.TestCase):
    def test_pages_workflow_fetches_rpm_metadata(self) -> None:
        workflow = (PROJECT_DIR / ".github/workflows/pages.yml").read_text(encoding="utf-8")
        command, = (
            line.strip().removeprefix("run: ")
            for line in workflow.splitlines()
            if line.strip().startswith("run: python3 linux/packaging/rpm/repository.py fetch ")
        )
        _, script, *args = shlex.split(command)
        script = PROJECT_DIR / script
        with tempfile.TemporaryDirectory() as directory:
            args = [arg.replace("$RUNNER_TEMP", directory) for arg in args]
            with (
                patch.object(sys, "argv", [str(script), *args]),
                patch.object(sys, "path", [str(script.parent), *sys.path]),
                patch.dict(os.environ, {"GITHUB_TOKEN": "test-token"}),
                patch("urllib.request.urlopen", side_effect=HTTPError("", 404, "Not Found", {}, None)) as fetch,
            ):
                runpy.run_path(str(script), run_name="__main__")
            fetch.assert_called_once()

    def test_normal_website_build_includes_the_rpm_page(self) -> None:
        website = PROJECT_DIR / "website"
        result = subprocess.run(["bun", "run", "build"], cwd=website, capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)
        page = (website / "build/rpm/index.html").read_text(encoding="utf-8")
        self.assertIn("Plezy RPM repository", page)

    def test_published_install_page_links_to_its_repository_and_has_a_qr_asset(self) -> None:
        fingerprint = "a" * 64
        qr = b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>'
        rpm_index = b'<repomd/>'
        rpm_key = PROJECT_DIR / "linux/packaging/rpm/RPM-GPG-KEY-plezy"
        with tempfile.TemporaryDirectory(prefix="plezy-pages-fixture-") as directory:
            fixture = Path(directory) / "fdroid"
            fixture.mkdir()
            (fixture / "status.json").write_text(
                json.dumps({"repository": {"fingerprint": fingerprint}}), encoding="utf-8",
            )
            (fixture / "repository.svg").write_bytes(qr)
            rpm = Path(directory) / "rpm"
            (rpm / "repodata").mkdir(parents=True)
            (rpm / "repodata/repomd.xml").write_bytes(rpm_index)
            (rpm / rpm_key.name).write_bytes(rpm_key.read_bytes())
            result = subprocess.run(
                ["bash", "scripts/fdroid/build_pages.sh", str(fixture), str(rpm)],
                cwd=PROJECT_DIR, capture_output=True, text=True,
                env={**os.environ, "VITE_FLATPAK_DOWNLOAD_REDIRECT": "true"},
            )
            self.assertEqual(0, result.returncode, result.stderr)

        artifact = PROJECT_DIR / "website/build"
        install_page = f"{SITE_URL}/fdroid/"
        page = PageAssets()
        page.feed((artifact / "fdroid/index.html").read_text(encoding="utf-8"))
        self.assertIn(f"https://fdroid.link/#{REPOSITORY_URL}?fingerprint={fingerprint.upper()}", page.links)
        self.assertIn(f"{install_page}repository.svg", [urljoin(install_page, image) for image in page.images])
        self.assertEqual(qr, (artifact / "fdroid/repository.svg").read_bytes())
        self.assertEqual(rpm_index, (artifact / "rpm/repodata/repomd.xml").read_bytes())
        self.assertEqual(rpm_key.read_bytes(), (artifact / "rpm" / rpm_key.name).read_bytes())
        rpm_page = PageAssets()
        rpm_page.feed((artifact / "rpm/index.html").read_text(encoding="utf-8"))
        for arch in ("x64", "arm64"):
            self.assertIn(
                f"https://github.com/OpenMediaClient/plezy/releases/latest/download/plezy-linux-{arch}.rpm",
                rpm_page.links,
            )
        self.assertIn(f"{SITE_URL}/rpm/RPM-GPG-KEY-plezy", rpm_page.links)

        home_page = PageAssets()
        home_page.feed((artifact / "index.html").read_text(encoding="utf-8"))
        for arch in ("x64", "arm64"):
            github_download = "https://github.com/OpenMediaClient/plezy/releases/latest/download"
            self.assertIn(
                f"https://plezy.starlitluna.com/flatpak/download/latest/plezy-linux-{arch}.flatpak", home_page.links,
            )
            self.assertNotIn(f"{github_download}/plezy-linux-{arch}.flatpak", home_page.links)
            for extension in ("rpm", "deb", "AppImage", "pkg.tar.zst", "tar.gz"):
                self.assertIn(f"{github_download}/plezy-linux-{arch}.{extension}", home_page.links)


if __name__ == "__main__":
    unittest.main()
