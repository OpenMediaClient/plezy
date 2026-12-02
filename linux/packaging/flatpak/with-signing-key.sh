#!/usr/bin/env bash
set -euo pipefail

public_key="$(dirname "${BASH_SOURCE[0]}")/plezy-flatpak.gpg"
: "${FLATPAK_GPG_PRIVATE_KEY:?Flatpak signing key is required}"
signing_home=$(mktemp -d)
trap 'gpgconf --homedir "$signing_home" --kill gpg-agent || true; rm -rf -- "$signing_home"' EXIT
fingerprint=$(gpg --homedir "$signing_home" --batch --with-colons --show-keys "$public_key" |
  awk -F: '$1 == "fpr" && !seen++ { print $10 }')
printf '%s\n' "$FLATPAK_GPG_PRIVATE_KEY" | gpg --homedir "$signing_home" --batch --import
gpg --homedir "$signing_home" --batch --list-secret-keys "$fingerprint" >/dev/null
gpg --homedir "$signing_home" --batch --export "$fingerprint" | cmp "$public_key" -
unset FLATPAK_GPG_PRIVATE_KEY
"$@" --gpg-sign "$fingerprint" --gpg-homedir "$signing_home"
