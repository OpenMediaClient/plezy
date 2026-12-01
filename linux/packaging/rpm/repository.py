"""Sign release RPM metadata and publish it on Pages without copying the RPMs."""

import argparse
from configparser import ConfigParser
import gzip
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

from rpm_signing import PUBLIC_KEY, gpg, package_identity, signing_key, verify_packages


RPM_DIR = Path(__file__).resolve().parent
APP_ID = 'io.github.openmediaclient.plezy'
REPOSITORY = 'OpenMediaClient/plezy'
RELEASE_URL = f'https://github.com/{REPOSITORY}/releases/download'
REPOSITORY_ARCHIVE = 'plezy-rpm-repodata.tar.gz'
ARCHITECTURES = {'x64': 'x86_64', 'arm64': 'aarch64'}
MAX_METADATA_SIZE = 16 * 1024 * 1024


def validate_version(version: str) -> None:
    if re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version) is None:
        raise ValueError(f'Expected a stable release version, got {version!r}')


def build_repository(artifacts: Path, version: str, archive: Path) -> None:
    secret = os.environ.pop('PLEZY_RPM_SIGNING_KEY', '')
    validate_version(version)
    packages = [artifacts / f'linux-{arch}' / f'plezy-linux-{arch}.rpm' for arch in ARCHITECTURES]
    verify_packages(packages)
    with signing_key(secret) as (home, fingerprint), tempfile.TemporaryDirectory() as temporary:
        staging = Path(temporary)
        revisions = set()
        for package, arch in zip(packages, ARCHITECTURES.values(), strict=True):
            name, epoch, rpm_version, release, rpm_arch = package_identity(package)
            if (name, rpm_version, rpm_arch) != (APP_ID, version, arch):
                raise ValueError(f'Unexpected package identity in {package.name}')
            revisions.add((epoch, release))
            shutil.copyfile(package, staging / package.name)
        if len(revisions) != 1:
            raise ValueError('RPMs must have the same epoch and release across architectures')

        subprocess.run([
            'createrepo_c', '--no-database', '--general-compress-type', 'gz',
            '--baseurl', f'{RELEASE_URL}/{version}/', str(staging),
        ], check=True)
        metadata = staging / 'repodata' / 'repomd.xml'
        gpg(home, '--local-user', fingerprint, '--digest-algo', 'SHA256', '--armor', '--detach-sign', str(metadata))
        with tarfile.open(archive, 'w:gz') as output:
            output.add(metadata.parent, arcname='repodata')


def extract_metadata(archive: Path, destination: Path) -> None:
    with tarfile.open(archive, 'r:gz') as source:
        seen = set()
        size = 0
        for member in source:
            path = PurePosixPath(member.name)
            if member.isdir() and path == PurePosixPath('repodata'):
                continue
            if (
                not member.isfile() or len(path.parts) != 2 or path.parts[0] != 'repodata'
                or path.name == '..' or path in seen
            ):
                raise ValueError(f'Unexpected RPM metadata archive entry: {member.name}')
            size += member.size
            if size > MAX_METADATA_SIZE:
                raise ValueError('RPM repository metadata exceeds the size limit')
            seen.add(path)
            source.extract(member, destination, filter='data')


def validate_metadata(directory: Path, version: str, assets: dict[str, dict]) -> None:
    metadata = directory / 'repodata' / 'repomd.xml'
    with tempfile.TemporaryDirectory(prefix='plezy-rpm-verify-') as temporary:
        home = Path(temporary)
        gpg(home, '--import', str(PUBLIC_KEY))
        gpg(home, '--verify', str(metadata) + '.asc', str(metadata))

    index = ET.parse(metadata)
    primary = None
    for record in index.findall('./{*}data'):
        location = record.find('./{*}location').attrib['href']
        checksum = record.find('./{*}checksum')
        path = directory / location
        if path.parent != metadata.parent or path.is_symlink() or not path.is_file():
            raise ValueError(f'Unexpected RPM repository metadata path: {location}')
        if checksum.attrib['type'] != 'sha256' or hashlib.sha256(path.read_bytes()).hexdigest() != checksum.text:
            raise ValueError(f'RPM repository metadata checksum mismatch: {location}')
        if record.attrib['type'] == 'primary':
            primary = path
    if primary is None:
        raise ValueError('RPM repository has no primary metadata')

    expected = {f'plezy-linux-{arch}.rpm': rpm_arch for arch, rpm_arch in ARCHITECTURES.items()}
    revisions = set()
    with gzip.open(primary) as stream:
        packages = ET.parse(stream).findall('./{*}package')
    for package in packages:
        location = package.find('./{*}location').attrib
        filename = location['href']
        checksum = package.find('./{*}checksum')
        rpm_version = package.find('./{*}version').attrib
        identity = (package.findtext('./{*}name'), package.findtext('./{*}arch'), rpm_version['ver'])
        if (
            filename not in expected or identity != (APP_ID, expected[filename], version)
            or location.get('{http://www.w3.org/XML/1998/namespace}base') != f'{RELEASE_URL}/{version}/'
            or checksum.attrib['type'] != 'sha256'
            or assets.get(filename, {}).get('digest') != f'sha256:{checksum.text}'
        ):
            raise ValueError(f'RPM metadata does not match the release asset {filename}')
        revisions.add((rpm_version['epoch'], rpm_version['rel']))
        del expected[filename]
    if expected:
        raise ValueError(f'RPM metadata is missing release assets: {", ".join(expected)}')
    if len(revisions) != 1:
        raise ValueError('RPM metadata must have the same epoch and release across architectures')


def fetch_repository(destination: Path) -> None:
    request = Request(f'https://api.github.com/repos/{REPOSITORY}/releases/latest', headers={
        'Authorization': f'Bearer {os.environ["GITHUB_TOKEN"]}',
        'Accept': 'application/vnd.github+json',
    })
    try:
        with urlopen(request, timeout=30) as response:
            release = json.load(response)
    except HTTPError as error:
        if error.code == 404:
            print('The RPM repository is waiting for the first stable release.')
            return
        raise

    version = release['tag_name']
    validate_version(version)
    assets = {asset['name']: asset for asset in release['assets']}
    if REPOSITORY_ARCHIVE not in assets:
        raise ValueError(f'Release {version} is missing {REPOSITORY_ARCHIVE}')
    with tempfile.TemporaryDirectory() as temporary:
        staging = Path(temporary)
        url = f'{RELEASE_URL}/{version}/{REPOSITORY_ARCHIVE}'
        with urlopen(url, timeout=60) as response:
            contents = response.read(MAX_METADATA_SIZE + 1)
        if len(contents) > MAX_METADATA_SIZE:
            raise ValueError('Downloaded RPM metadata exceeds the size limit')
        if assets[REPOSITORY_ARCHIVE]['digest'] != f'sha256:{hashlib.sha256(contents).hexdigest()}':
            raise ValueError('RPM repository archive does not match the release digest')
        archive = staging / REPOSITORY_ARCHIVE
        archive.write_bytes(contents)
        extract_metadata(archive, staging)
        validate_metadata(staging, version, assets)
        destination.mkdir(parents=True)
        shutil.move(staging / 'repodata', destination)
        shutil.copyfile(PUBLIC_KEY, destination / PUBLIC_KEY.name)
        # The standalone download can bootstrap the repo before the RPM is installed.
        configuration = ConfigParser(interpolation=None)
        configuration.read(RPM_DIR / 'plezy.repo', encoding='utf-8')
        repo = configuration['openmediaclient-plezy']
        repo['gpgkey'] = f"{repo['baseurl'].rstrip('/')}/{PUBLIC_KEY.name}"
        with (destination / 'plezy.repo').open('w', encoding='utf-8') as output:
            configuration.write(output, space_around_delimiters=False)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    build = commands.add_parser('build')
    build.add_argument('--artifacts', required=True, type=Path)
    build.add_argument('--version', required=True)
    build.add_argument('--output', required=True, type=Path)
    fetch = commands.add_parser('fetch')
    fetch.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.command == 'build':
        build_repository(args.artifacts, args.version, args.output)
    else:
        fetch_repository(args.output)


if __name__ == '__main__':
    main()
