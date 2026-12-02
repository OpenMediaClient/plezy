import gzip
from pathlib import Path
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from gi.repository import GLib

from config import APP_ID, BRANCH, ICON_URL, PUBLIC_KEY, REPOSITORY_URL
from metadata import note_paragraphs


def read_bundle_metadata(bundle: Path):
    # Flatpak stores the standalone install settings in the OSTree delta superblock,
    # separate from the signed app commit. Read the same metadata as the installer.
    delta_type = GLib.VariantType.new("(a{sv}tayay(a{sv}aya(say)sstayay)aya(uayttay)a(yaytt))")
    mapped = GLib.MappedFile.new(str(bundle), False)
    delta = GLib.Variant.new_from_bytes(delta_type, mapped.get_bytes(), False)
    return delta.get_child_value(0)


def bundle_bytes(metadata, name):
    value = metadata.lookup_value(name, GLib.VariantType.new("ay"))
    return value.get_data_as_bytes().get_data() if value is not None else b""


def verify_bundle_origin(bundle: Path) -> None:
    metadata = read_bundle_metadata(bundle)
    origin = metadata.lookup_value("origin", GLib.VariantType.new("s"))
    if origin is None or origin.get_string() != REPOSITORY_URL:
        raise SystemExit(f"{bundle.name} must embed the Plezy Flatpak update URL {REPOSITORY_URL}")
    if bundle_bytes(metadata, "gpg-keys") != PUBLIC_KEY.read_bytes():
        raise SystemExit(f"{bundle.name} must embed the pinned Plezy Flatpak public key")


def import_verified_bundle(bundle: Path, arch: str, repository: Path) -> None:
    ref = f"app/{APP_ID}/{arch}/{BRANCH}"
    target = f"--repo={repository}"
    if not repository.exists():
        subprocess.run(["ostree", "init", "--mode=archive", target], check=True)

    with tempfile.TemporaryDirectory(prefix="plezy-flatpak-import-") as temporary:
        source = Path(temporary) / "repo"
        try:
            subprocess.run(["ostree", "init", "--mode=archive", f"--repo={source}"], check=True)
            subprocess.run(["flatpak", "build-import-bundle", "--no-update-summary", str(source), str(bundle)], check=True)
            subprocess.run([
                "ostree", "remote", "add", target, "--set=gpg-verify=true", f"--gpg-import={PUBLIC_KEY}",
                "incoming", source.as_uri(),
            ], check=True)
            try:
                subprocess.run([
                    "ostree", "pull", "--untrusted", "--mirror", target, "incoming", ref,
                ], check=True)
            finally:
                subprocess.run(["ostree", "remote", "delete", target, "incoming"], check=True)
        except subprocess.CalledProcessError as error:
            raise SystemExit(f"Could not verify {bundle.name} for {ref}") from error
    verify_bundle_origin(bundle)


def read_ostree_file(repository: Path, ref: str, path: str) -> bytes:
    return subprocess.check_output(["ostree", "cat", f"--repo={repository}", ref, path])


def verify_changelog(component, version: str, expected: list[str], source: str) -> None:
    release = component.find("releases/release") if component is not None else None
    if (
        release is None or release.get("version") != version or not expected
        or [entry.text for entry in release.findall("description/p")] != expected
    ):
        raise SystemExit(f"{source} changelog does not match GitHub release {version}")


def verify_catalogue(xml: bytes, version: str, notes: list[str], source: str, icons) -> None:
    component = ET.fromstring(xml).find(f"component[id='{APP_ID}']")
    verify_changelog(component, version, notes, source)
    if component.findtext("icon[@type='remote']") != ICON_URL:
        raise SystemExit(f"{source} must advertise the Plezy AppStream icon at {ICON_URL}")
    for size in (64, 128):
        entry = component.findtext(f"icon[@type='cached'][@width='{size}'][@height='{size}']")
        if entry != f"{APP_ID}.png" or not icons(size).startswith(b"\x89PNG\r\n\x1a\n"):
            raise SystemExit(f"{source} is missing the {size}px AppStream icon")


def verify_bundle_appstream(bundle: Path, repository: Path, arch: str, version: str, notes: str) -> None:
    expected = note_paragraphs(notes)
    ref = f"app/{APP_ID}/{arch}/{BRANCH}"
    metainfo = read_ostree_file(repository, ref, f"/files/share/metainfo/{APP_ID}.metainfo.xml")
    verify_changelog(ET.fromstring(metainfo), version, expected, f"{bundle.name} metainfo")
    metadata = read_bundle_metadata(bundle)
    catalogue = bundle_bytes(metadata, "appdata")
    if not catalogue:
        raise SystemExit(f"{bundle.name} is missing its compiled AppStream catalogue")
    verify_catalogue(gzip.decompress(catalogue), version, expected, f"{bundle.name} AppStream",
                     lambda size: bundle_bytes(metadata, f"icon-{size}"))


def verify_repository_appstream(repository: Path, arch: str, version: str, notes: str) -> None:
    ref = f"appstream2/{arch}"
    verify_catalogue(read_ostree_file(repository, ref, "/appstream.xml"), version, note_paragraphs(notes), ref,
                     lambda size: read_ostree_file(repository, ref, f"/icons/{size}x{size}/{APP_ID}.png"))
