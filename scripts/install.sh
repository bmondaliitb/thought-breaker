#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
INSTALL_MODE="system"
INSTALL_PREFIX="/usr/local"

usage() {
    cat <<'EOF'
Usage: scripts/install.sh [--user|--system]

  --user    Install into ~/.local without sudo.
  --system  Install into /usr/local, using sudo when required (default).
EOF
}

for install_arg in "$@"; do
    case "$install_arg" in
        --user)
            INSTALL_MODE="user"
            INSTALL_PREFIX="${HOME}/.local"
            ;;
        --system)
            INSTALL_MODE="system"
            INSTALL_PREFIX="/usr/local"
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Unknown option: $install_arg" >&2
            usage >&2
            exit 2
            ;;
    esac
done

if [[ "$INSTALL_MODE" == "user" ]]; then
    make -C "$PROJECT_ROOT" install PREFIX="$INSTALL_PREFIX"
else
    if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
        make -C "$PROJECT_ROOT" install PREFIX="$INSTALL_PREFIX"
    else
        command -v sudo >/dev/null 2>&1 || {
            echo "System installation needs root or sudo; use --user instead." >&2
            exit 1
        }
        sudo make -C "$PROJECT_ROOT" install PREFIX="$INSTALL_PREFIX"
    fi
fi

DESKTOP_DIR="$INSTALL_PREFIX/share/applications"
if command -v update-desktop-database >/dev/null 2>&1 && [[ -d "$DESKTOP_DIR" ]]; then
    if [[ "$INSTALL_MODE" == "system" && "${EUID:-$(id -u)}" -ne 0 ]]; then
        sudo update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1 || true
    else
        update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1 || true
    fi
fi

echo "Thought Breaker installed in $INSTALL_PREFIX"
