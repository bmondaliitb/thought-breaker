#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
project_root="$(cd -- "${script_dir}/.." && pwd)"
venv_dir="${project_root}/.venv-macos"
icon_path="${project_root}/build/macos/ThoughtBreaker.icns"

if [[ "$(uname -s)" != "Darwin" ]]; then
    echo "The macOS app bundle must be built on macOS." >&2
    exit 1
fi

if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 is required." >&2
    exit 1
fi

if ! python3 -c \
    'import cairo, gi; gi.require_foreign("cairo"); gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1"); from gi.repository import Adw, Gtk' \
    >/dev/null 2>&1; then
    echo "GTK4, Libadwaita, PyGObject, or Pycairo is missing." >&2
    echo "Install them with: brew install pygobject3 gtk4 libadwaita adwaita-icon-theme" >&2
    exit 1
fi

"${script_dir}/create-icns.sh"

if [[ ! -f "${icon_path}" ]]; then
    echo "Icon generation did not create the expected file: ${icon_path}" >&2
    exit 1
fi

if [[ ! -x "${venv_dir}/bin/python" ]]; then
    python3 -m venv --system-site-packages "${venv_dir}"
fi

"${venv_dir}/bin/python" -m pip install \
    --requirement "${script_dir}/requirements-build.txt"

cd "${project_root}"
"${venv_dir}/bin/python" -m PyInstaller \
    --noconfirm \
    --clean \
    "${script_dir}/ThoughtBreaker.spec"

app_path="${project_root}/dist/Thought Breaker.app"
if ! find "${app_path}/Contents" -type f -name '_gi_cairo*.so' -print -quit | grep -q .; then
    echo "The app bundle is missing PyGObject's Cairo integration (_gi_cairo)." >&2
    exit 1
fi
if ! find "${app_path}/Contents" -type f -name '_cairo*.so' -print -quit | grep -q .; then
    echo "The app bundle is missing Pycairo (_cairo)." >&2
    exit 1
fi

echo
echo "Built ${app_path}"
echo "Open it with: open \"${app_path}\""
