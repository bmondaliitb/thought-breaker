#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
project_root="$(cd -- "${script_dir}/.." && pwd)"
source_png="${1:-${project_root}/icons/thought-breaker-logo.png}"
output_icns="${2:-${project_root}/build/macos/ThoughtBreaker.icns}"
iconset="${project_root}/build/macos/ThoughtBreaker.iconset"

if [[ "$(uname -s)" != "Darwin" ]]; then
    echo "This script needs macOS because it uses sips and iconutil." >&2
    exit 1
fi

for command_name in sips iconutil; do
    if ! command -v "${command_name}" >/dev/null 2>&1; then
        echo "Missing required macOS tool: ${command_name}" >&2
        exit 1
    fi
done

if [[ ! -f "${source_png}" ]]; then
    echo "Logo not found: ${source_png}" >&2
    exit 1
fi

mkdir -p "${iconset}" "$(dirname -- "${output_icns}")"

make_icon() {
    local pixels="$1"
    local filename="$2"
    sips -z "${pixels}" "${pixels}" "${source_png}" \
        --out "${iconset}/${filename}" >/dev/null
}

make_icon 16 icon_16x16.png
make_icon 32 icon_16x16@2x.png
make_icon 32 icon_32x32.png
make_icon 64 icon_32x32@2x.png
make_icon 128 icon_128x128.png
make_icon 256 icon_128x128@2x.png
make_icon 256 icon_256x256.png
make_icon 512 icon_256x256@2x.png
make_icon 512 icon_512x512.png
make_icon 1024 icon_512x512@2x.png

iconutil -c icns "${iconset}" -o "${output_icns}"
echo "Created ${output_icns}"
