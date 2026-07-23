#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
project_root="$(cd -- "${script_dir}/.." && pwd)"
app_path="${1:-${project_root}/dist/Thought Breaker.app}"
archive_path="${project_root}/dist/Thought-Breaker-macOS.zip"

if [[ "$(uname -s)" != "Darwin" ]]; then
    echo "Signing and notarization must run on macOS." >&2
    exit 1
fi

if [[ ! -d "${app_path}" ]]; then
    echo "App bundle not found: ${app_path}" >&2
    exit 1
fi

if [[ -z "${MACOS_CODESIGN_IDENTITY:-}" ]]; then
    echo "Set MACOS_CODESIGN_IDENTITY to your Developer ID Application certificate." >&2
    exit 1
fi

if [[ -z "${MACOS_NOTARY_PROFILE:-}" ]]; then
    echo "Set MACOS_NOTARY_PROFILE to a notarytool keychain profile." >&2
    exit 1
fi

codesign \
    --deep \
    --force \
    --options runtime \
    --timestamp \
    --sign "${MACOS_CODESIGN_IDENTITY}" \
    "${app_path}"

codesign --verify --deep --strict --verbose=2 "${app_path}"
ditto -c -k --sequesterRsrc --keepParent "${app_path}" "${archive_path}"
xcrun notarytool submit \
    "${archive_path}" \
    --keychain-profile "${MACOS_NOTARY_PROFILE}" \
    --wait
xcrun stapler staple "${app_path}"
xcrun stapler validate "${app_path}"
spctl --assess --type execute --verbose=2 "${app_path}"

echo "Signed and notarized ${app_path}"
echo "Distribution archive: ${archive_path}"
