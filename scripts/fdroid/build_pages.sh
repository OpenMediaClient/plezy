#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
feed="$(realpath -m "$1")"
rpm=""
if [[ $# -ge 2 ]]; then
  rpm="$(realpath -m "$2")"
fi
cd "$project_dir/website"

fdroid_static=""
rpm_static=""
cleanup() {
  [[ -z "$fdroid_static" ]] || rm -rf -- "$fdroid_static"
  [[ -z "$rpm_static" ]] || rm -rf -- "$rpm_static"
}
trap cleanup EXIT

unset VITE_FDROID_FINGERPRINT VITE_RPM_REPO_AVAILABLE
if [[ -f "$feed/status.json" ]]; then
  mkdir static/fdroid
  fdroid_static=static/fdroid
  cp -R "$feed/." static/fdroid/
  VITE_FDROID_FINGERPRINT="$(jq -r .repository.fingerprint "$feed/status.json")"
  export VITE_FDROID_FINGERPRINT
fi

if [[ -n "$rpm" && -f "$rpm/repodata/repomd.xml" ]]; then
  mkdir static/rpm
  rpm_static=static/rpm
  cp -R "$rpm/." "$rpm_static/"
  export VITE_RPM_REPO_AVAILABLE=true
fi

PLEZY_PAGES=true bun run build
