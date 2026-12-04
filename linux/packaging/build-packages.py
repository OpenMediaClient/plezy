#!/usr/bin/env python3
import argparse
from datetime import datetime, timezone
from email.utils import format_datetime
import os
import subprocess
import shutil
import sys
import tempfile
from pathlib import Path
import xml.etree.ElementTree as ET

SCRIPT_DIR = Path(__file__).parent.resolve()
PROJECT_ROOT = SCRIPT_DIR.parent.parent

BUILD_DIR = Path(os.environ["BUILD_DIR"]) if "BUILD_DIR" in os.environ else PROJECT_ROOT / "build/linux/x64/release/bundle"
OUTPUT_DIR = Path(os.environ.get("OUTPUT_DIR", PROJECT_ROOT))
ARCH_SUFFIX = os.environ.get("ARCH_SUFFIX", "x64")
APP_ID = "io.github.openmediaclient.plezy"
ARTIFACT_PREFIX = "plezy"

METADATA = {
    "name": APP_ID,
    "license": "GPL-3.0",
    "vendor": "OpenMediaClient",
    "maintainer": "OpenMediaClient <noreply@github.com>",
    "url": "https://github.com/OpenMediaClient/plezy",
    "description": "A modern Plex and Jellyfin client for desktop and mobile",
}

ICON_SIZES = [16, 32, 48, 64, 128, 256, 512]

ARCH_MAP = {
    "x64": {"deb": "amd64", "rpm": "x86_64", "pacman": "x86_64"},
    "arm64": {"deb": "arm64", "rpm": "aarch64", "pacman": "aarch64"},
}

DISTROS = {
    "deb": {
        "type": "deb",
        "category": "video",
        "ext": "deb",
        "compression": ["--deb-compression", "xz", "--deb-priority", "optional"],
        # The native video plane links wayland-client, wayland-egl and EGL, and
        # bundle-libs.sh deliberately never bundles those: they are coupled to
        # the running compositor and GPU driver. So they have to be declared.
        #
        # libmpv itself travels *in* the package rather than being depended on,
        # because the plane needs the pinned Wayland-enabled build - a distro
        # libmpv without Wayland silently drops hwdec to vaapi-copy. That means
        # the libraries the host libmpv used to drag in transitively are now ours
        # to declare: libva and its drm/wayland backends for hwdec, and drm/gbm
        # underneath them.
        #
        # The X11 and xcb entries are not a mistake on a Wayland-only video
        # path: GTK links them whatever backend it runs, and ffmpeg's VA-API
        # brings libva-x11 with it. They used to arrive via the host gtk3 and
        # mpv packages.
        #
        # Miss any one of these and the loader fails before main() runs, so
        # check-bundle-host-deps.py re-derives the whole list from the built
        # bundle rather than trusting this comment - main() below runs it before
        # anything is packaged, and the release workflow runs it again.
        "depends": [
            "desktop-file-utils",  # postinst refreshes the URL handler cache
            "libgtk-3-0",
            "libepoxy0",
            "libasound2",
            "libevdev2",
            "libglib2.0-0",
            "libwayland-client0",
            "libwayland-cursor0",
            "libwayland-egl1",
            "libegl1",
            # libEGL.so.1 defers to libGLdispatch.so.0, which is a separate
            # package Debian only pulls in behind libegl1. The runner links it
            # directly, so it is declared directly.
            "libglvnd0",
            "libva2",
            "libva-drm2",
            "libva-wayland2",
            "libva-x11-2",
            "libdrm2",
            "libgbm1",
            "libx11-6",
            "libx11-xcb1",
            "libxext6",
            "libxcb1",
            "libxcb-dri3-0",
            "libxcb-render0",
            "libxcb-shm0",
        ],
    },
    "rpm": {
        "ext": "rpm",
        # Fedora splits glvnd: libglvnd-egl carries libEGL.so.1 but the
        # libGLdispatch.so.0 it defers to lives in the base libglvnd package.
        "depends": [
            "desktop-file-utils",  # its transaction trigger refreshes the URL handler cache
            "gtk3",
            "libepoxy",
            "alsa-lib",
            "libevdev",
            "glib2",
            "libwayland-client",
            "libwayland-cursor",
            "libwayland-egl",
            "libglvnd",
            "libglvnd-egl",
            "libva",
            "libdrm",
            "mesa-libgbm",
            "libX11",
            "libX11-xcb",
            "libXext",
            "libxcb",
        ],
    },
    "pacman": {
        "type": "pacman",
        "category": None,
        "ext": "pkg.tar.zst",
        "compression": ["--pacman-compression", "zstd"],
        # Arch ships every libwayland-* in the one `wayland` package, libglvnd is
        # what provides both libEGL.so.1 and libGLdispatch.so.0, mesa is what
        # provides libgbm.so.1, and libx11 carries libX11-xcb.so.1 alongside
        # libX11.so.6.
        "depends": [
            "gtk3",
            "libepoxy",
            "alsa-lib",
            "libevdev",
            "glib2",
            "wayland",
            "libglvnd",
            "libva",
            "libdrm",
            "mesa",
            "libx11",
            "libxext",
            "libxcb",
        ],
    },
}


def get_version() -> str:
    """Extract the version (without build metadata) from pubspec.yaml."""
    # Imported here rather than at module load: the guard tests run a copy of
    # this script from a temp dir where the sibling scripts/ tree is absent.
    sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
    from pubspec_version import parse_pubspec_version

    pubspec = PROJECT_ROOT / "pubspec.yaml"
    version, _build = parse_pubspec_version(pubspec.read_text(encoding="utf-8"))
    return version.split("+", 1)[0]


def generate_icons():
    """Generate icons at multiple sizes using ImageMagick."""
    print("Generating icons...")
    source = PROJECT_ROOT / "assets/plezy.png"

    for size in ICON_SIZES:
        dest_dir = SCRIPT_DIR / f"icons/{size}x{size}"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / "plezy.png"

        # Try magick (ImageMagick 7) first, then convert (ImageMagick 6)
        for cmd in ["magick", "convert"]:
            if shutil.which(cmd):
                subprocess.run([cmd, str(source), "-resize", f"{size}x{size}", str(dest)], check=True)
                break
        else:
            print(f"Warning: ImageMagick not found, copying original icon for {size}x{size}")
            shutil.copy(source, dest)


def get_file_mappings(metainfo: Path) -> list[str]:
    """Get file mappings for fpm."""
    mappings = [
        f"{BUILD_DIR}/=/opt/plezy/",
        f"{SCRIPT_DIR}/{APP_ID}.desktop=/usr/share/applications/{APP_ID}.desktop",
        f"{metainfo}=/usr/share/metainfo/{APP_ID}.metainfo.xml",
        f"{SCRIPT_DIR}/plezy.sh=/usr/bin/plezy",
    ]

    for size in ICON_SIZES:
        mappings.append(
            f"{SCRIPT_DIR}/icons/{size}x{size}/plezy.png=/usr/share/icons/hicolor/{size}x{size}/apps/{APP_ID}.png"
        )

    return mappings


def rpm_changelog(version: str, date: datetime, paragraphs: list[str]) -> str:
    weekday, day, month, year, *_ = format_datetime(date).split()
    header = f"* {weekday.rstrip(',')} {month} {day} {year} {METADATA['maintainer']} - {version}-1"
    # A release can contain literal RPM macros. Escape '%' in the spec text.
    entries = [f"- {paragraph.replace('%', '%%')}" for paragraph in paragraphs]
    return "\n".join([header, *entries, ""])


def build_rpm(version: str, arch: str, depends: list[str], output: Path, secret: str,
              files: list[str], changelog: str):
    rpm_dir = SCRIPT_DIR / 'rpm'
    sys.path.insert(0, str(rpm_dir))
    from rpm_signing import PUBLIC_KEY, package_identity, signing_key, verify_packages

    public_key = Path(os.environ.get('PLEZY_RPM_PUBLIC_KEY', PUBLIC_KEY)).resolve()
    with signing_key(secret, public_key) as (home, fingerprint), tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        stage = work / 'stage'
        for mapping in files:
            source, destination = mapping.split('=', 1)
            path = stage / destination.lstrip('/')
            if Path(source).is_dir():
                shutil.copytree(source, path, symlinks=True, dirs_exist_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, path)

        release_files = {
            f'usr/share/licenses/{APP_ID}/LICENSE': PROJECT_ROOT / 'LICENSE',
            'etc/yum.repos.d/plezy.repo': rpm_dir / 'plezy.repo',
            'etc/pki/rpm-gpg/RPM-GPG-KEY-plezy': public_key,
        }
        for relative, source in release_files.items():
            path = stage / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, path)
            path.chmod(0o644)
        for program in (stage / 'usr/bin/plezy', stage / 'opt/plezy/plezy', stage / 'opt/plezy/lib/crashpad_handler'):
            if program.is_file():
                program.chmod(0o755)

        spec = work / 'plezy.spec'
        spec.write_text((rpm_dir / 'plezy.spec').read_text(encoding='utf-8') + changelog, encoding='utf-8')
        subprocess.run([
            'rpmbuild', '-bb', '--target', arch, '--define', f'_topdir {work}',
            '--define', f'_tmppath {work}',
            '--define', f'plezy_stagedir {stage}', '--define', f'plezy_version {version}',
            '--define', 'plezy_requires ' + ', '.join(depends),
            str(spec),
        ], check=True)
        packages = list((work / 'RPMS' / arch).glob('*.rpm'))
        if len(packages) != 1:
            raise ValueError(f'Expected one {arch} RPM, got {len(packages)}')
        package = packages[0]
        name, _, built_version, _, built_arch = package_identity(package)
        if (name, built_version, built_arch) != (APP_ID, version, arch):
            raise ValueError(f'Unexpected package identity in {package.name}')
        subprocess.run([
            'rpmsign', '--define', f'_gpg_path {home}', '--define', f'_gpg_name {fingerprint}',
            '--define', '_gpg_digest_algo sha256', '--addsign', str(package),
        ], check=True)
        verify_packages([package], public_key)
        shutil.move(package, output)


def build_package(distro: str, version: str, rpm_signing_key: str, files: list[str], changelog: str,
                  notes_path: Path | None):
    """Build a package for the specified distro."""
    config = DISTROS[distro]
    arch = ARCH_MAP[ARCH_SUFFIX][distro]
    output_file = OUTPUT_DIR / f"{ARTIFACT_PREFIX}-linux-{ARCH_SUFFIX}.{config['ext']}"

    print(f"Building .{config['ext']} package ({arch})...")

    if distro == 'rpm':
        build_rpm(version, arch, config['depends'], output_file, rpm_signing_key, files, changelog)
        print(f"Created: {output_file}")
        return

    cmd = [
        "fpm",
        "-s", "dir",
        "-t", config["type"],
        "-n", METADATA["name"],
        "-v", version,
        "--iteration", "1",
        "--license", METADATA["license"],
        "--vendor", METADATA["vendor"],
        "--maintainer", METADATA["maintainer"],
        "--url", METADATA["url"],
        "--description", METADATA["description"],
        "--architecture", arch,
    ]

    if config["category"]:
        cmd.extend(["--category", config["category"]])

    for dep in config["depends"]:
        cmd.extend(["--depends", dep])

    cmd.extend(config["compression"])

    cmd.extend([
        "--after-install", str(SCRIPT_DIR / "after-install.sh"),
        "--after-remove", str(SCRIPT_DIR / "after-remove.sh"),
        "--package", str(output_file),
    ])

    if notes_path and distro == 'deb':
        cmd.extend(['--deb-upstream-changelog', str(notes_path)])
    cmd.extend(files)
    if notes_path and distro == 'pacman':
        cmd.append(f'{notes_path}=/.CHANGELOG')

    subprocess.run(cmd, check=True)
    print(f"Created: {output_file}")


def main():
    parser = argparse.ArgumentParser(description='Package the resolved Plezy Linux bundle')
    parser.add_argument('--format', action='append', choices=DISTROS, help='build only the selected format(s)')
    parser.add_argument('--release-notes', type=Path, help='Markdown changelog for a tagged release')
    args = parser.parse_args()
    formats = args.format or list(DISTROS)
    rpm_signing_key = os.environ.pop('PLEZY_RPM_SIGNING_KEY', '')
    # Verify build exists
    if not BUILD_DIR.exists():
        print(f"Error: Build directory not found at {BUILD_DIR}")
        print("Please run 'flutter build linux --release' first or set BUILD_DIR.")
        # The runner requires pkg-config to find mpv, and nothing exports
        # PKG_CONFIG_PATH for the build. Without it, the build either cannot
        # configure at all or - worse, because it looks like success - links
        # whatever distro libmpv happens to be installed instead of the pinned
        # Wayland-enabled one these packages assume. CI sets this explicitly for
        # the same reason and installs no libmpv-dev.
        print("The build needs the pinned libmpv on its pkg-config path:")
        print("  python3 scripts/fetch_linux_libmpv.py --dest libmpv-prefix")
        print('  PKG_CONFIG_PATH="$(pwd)/libmpv-prefix/lib/pkgconfig:$(pwd)/libmpv-prefix/lib/x86_64-linux-gnu/pkgconfig" \\')
        print("    flutter build linux --release")
        exit(1)

    # None of the three package manifests declares a host libmpv any more,
    # because the plane needs the pinned Wayland-enabled build and so ships it.
    # That makes a bundle without one unpackageable rather than merely thinner:
    # the runner's DT_NEEDED libmpv.so.2 would be satisfied by nothing and the
    # loader would fail before main(), on a package that installed cleanly.
    # Both workflows stage it first; this refuses the standalone path that the
    # message above otherwise invites.
    # The versioned soname, not `libmpv.so`. That bare name is the development
    # linker name; the runner records DT_NEEDED libmpv.so.2 and the loader will
    # not accept the unversioned file in its place. Matching `libmpv.so*` would
    # pass a staging tree carrying only the linker name - the exact failure this
    # check is named for, and the only thing standing between a hand-staged
    # bundle and a broken package when the host-dep guard is opted out of below.
    if not sorted((BUILD_DIR / "lib").glob("libmpv.so.[0-9]*")):
        print(f"Error: no libmpv found in {BUILD_DIR / 'lib'}")
        print("The packages declare no host libmpv, so one has to travel inside them.")
        print("Stage the bundle first, exactly as both workflows do:")
        # meson installs libmpv under an architecture triple on Debian and Ubuntu
        # while shaderc sits straight in lib/, which is why the two lines below
        # are not the same shape. The prebuilt mpv-build prefix preserves that
        # layout and the workflows locate libmpv the same way; a hardcoded
        # libmpv-prefix/lib/libmpv.so* finds nothing there.
        print('  cp -a "$(dirname "$(find libmpv-prefix -name libmpv.so | head -1)")"/libmpv.so* <bundle>/lib/')
        # The pinned libmpv links libshaderc_shared, which the prefix carries in
        # lib/ - not a directory the loader searches. bundle-libs.sh cannot
        # recover it either: it resolves what ldd reports, and ldd cannot find a
        # soname that is only in the extracted prefix. So it is copied by hand
        # before the walk, or the bundle gets an unpinned host shaderc at best.
        print("  cp -a libmpv-prefix/lib/libshaderc_shared.so* <bundle>/lib/")
        print("  bash linux/packaging/bundle-libs.sh <bundle>")
        exit(1)

    # Nothing above reconciles the hand-maintained depends lists with what the
    # staged bundle actually loads, and a package that is short one host library
    # installs cleanly and then dies in the loader. Run the guard that does
    # reconcile them before any package exists. As a subprocess under this
    # interpreter, so its exit code and ::error:: annotations arrive unaltered.
    guard = SCRIPT_DIR / "check-bundle-host-deps.py"
    # Truthy tokens only. `PLEZY_SKIP_HOST_DEP_CHECK=0` reads to almost everyone
    # as "do not skip", and a bare non-empty test would have done the opposite -
    # which is the single outcome this whole block exists to prevent.
    skip = os.environ.get("PLEZY_SKIP_HOST_DEP_CHECK", "").strip().lower()
    if skip in {"1", "true", "yes", "on"}:
        # The guard reads deb ownership out of dpkg-query, which Fedora and Arch
        # do not have, so it cannot run there at all. The opt-out is for that
        # case and is an environment variable precisely so it cannot happen by
        # accident: a skip the caller did not ask for would hand back exactly the
        # unverified package this check exists to prevent, so it is never silent.
        print("WARNING: PLEZY_SKIP_HOST_DEP_CHECK is set, so the host dependency guard did not run.")
        print(f"WARNING: the depends lists in {Path(__file__).name} are unverified against {BUILD_DIR}.")
    else:
        guard_result = subprocess.run([sys.executable, str(guard), str(BUILD_DIR)])
        if guard_result.returncode != 0:
            print(f"Error: {guard.name} failed, so no packages were built.")
            print("Declare the libraries it named, or - only on a host without dpkg-query, such as")
            print("Fedora or Arch - set PLEZY_SKIP_HOST_DEP_CHECK=1 to package without the check.")
            exit(guard_result.returncode)

    version = get_version()
    if 'rpm' in formats and not rpm_signing_key:
        sys.exit('PLEZY_RPM_SIGNING_KEY is required to build signed RPMs')
    print(f"Building {ARCH_SUFFIX} packages for {METADATA['name']} version {version}")

    # Make scripts executable
    for script in ["plezy.sh", "after-install.sh", "after-remove.sh"]:
        (SCRIPT_DIR / script).chmod(0o755)

    # Generate icons
    generate_icons()

    with tempfile.TemporaryDirectory(prefix='plezy-package-metadata-') as temporary:
        metainfo = SCRIPT_DIR / 'flatpak' / f'{APP_ID}.metainfo.xml'
        changelog = ''
        notes_path = None
        if args.release_notes:
            from flatpak.metadata import add_release

            date = datetime.now(timezone.utc)
            metadata = ET.parse(metainfo)
            releases = ET.SubElement(metadata.getroot(), 'releases')
            notes = args.release_notes.read_text(encoding='utf-8')
            paragraphs = add_release(releases, version, date.date().isoformat(), notes, METADATA['url'])
            if not paragraphs:
                parser.error('--release-notes must contain readable changelog text')
            changelog = rpm_changelog(version, date, paragraphs)
            notes_path = Path(temporary) / 'release-notes.md'
            notes_path.write_text(notes, encoding='utf-8')
            metainfo = Path(temporary) / metainfo.name
            metadata.write(metainfo, encoding='utf-8', xml_declaration=True)

        files = get_file_mappings(metainfo)
        for distro in formats:
            build_package(distro, version, rpm_signing_key, files, changelog, notes_path)

    print("\nAll packages built successfully!")
    for f in sorted(OUTPUT_DIR.glob(f"{ARTIFACT_PREFIX}-linux-{ARCH_SUFFIX}.*")):
        print(f"  {f}")


if __name__ == "__main__":
    main()
