"""Isolate the RPM signing key and verify output against the published key."""

from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import tempfile


PUBLIC_KEY = Path(__file__).with_name('RPM-GPG-KEY-plezy')


def package_identity(package: Path) -> tuple[str, str, str, str, str]:
    # Inspect the header separately from the isolated signature verification.
    output = subprocess.check_output([
        'rpm', '-qp', '--nosignature', '--queryformat',
        '%{NAME}\\n%{EPOCHNUM}\\n%{VERSION}\\n%{RELEASE}\\n%{ARCH}', str(package),
    ], text=True)
    name, epoch, version, release, arch = output.splitlines()
    return name, epoch, version, release, arch


def gpg(home: Path, *args: str, **kwargs):
    return subprocess.run(['gpg', '--homedir', str(home), '--batch', *args], check=True, **kwargs)


@contextmanager
def signing_key(secret: str, public_key: Path = PUBLIC_KEY):
    if not secret:
        raise ValueError('PLEZY_RPM_SIGNING_KEY is required to sign RPM releases')

    with tempfile.TemporaryDirectory(prefix='plezy-rpm-key-') as directory:
        home = Path(directory)
        try:
            listing = gpg(home, '--with-colons', '--show-keys', str(public_key), capture_output=True, text=True)
            fingerprint = next(line.split(':')[9] for line in listing.stdout.splitlines() if line.startswith('fpr:'))
            gpg(home, '--import', input=secret, text=True)
            gpg(home, '--list-secret-keys', fingerprint, stdout=subprocess.DEVNULL)
            yield home, fingerprint
        finally:
            subprocess.run(['gpgconf', '--homedir', str(home), '--kill', 'gpg-agent'], check=False)


def verify_packages(packages: list[Path], public_key: Path = PUBLIC_KEY) -> None:
    with tempfile.TemporaryDirectory(prefix='plezy-rpm-db-') as database:
        command = ['rpmkeys', '--define', '_keyring rpmdb', '--dbpath', database]
        subprocess.run([*command, '--import', str(public_key)], check=True)
        for package in packages:
            result = subprocess.run(
                [*command, '--checksig', '--verbose', str(package)], check=True, capture_output=True, text=True,
                env={**os.environ, 'LC_ALL': 'C'},
            )
            if not any('signature' in line.lower() and line.rstrip().endswith(': OK') for line in result.stdout.splitlines()):
                raise ValueError(f'{package.name} has no valid signature from {public_key.name}')
