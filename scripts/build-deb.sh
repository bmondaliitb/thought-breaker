#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PACKAGE_NAME="thought-breaker"
PACKAGE_VERSION="${VERSION:-$(awk '/^Version:/ { print $2; exit }' "$PROJECT_ROOT/packaging/fedora/thought-breaker.spec")}"
OUTPUT_DIR="$PROJECT_ROOT/dist"
STAGE_DIR=$(mktemp -d "${TMPDIR:-/tmp}/thought-breaker-deb.XXXXXX")

cleanup() {
    rm -rf "$STAGE_DIR"
}
trap cleanup EXIT

for required_command in dpkg-deb install sed; do
    command -v "$required_command" >/dev/null 2>&1 || {
        echo "Missing required command: $required_command" >&2
        exit 1
    }
done

if [[ -z "$PACKAGE_VERSION" ]]; then
    echo "Could not determine package version." >&2
    exit 1
fi

PACKAGE_ROOT="$STAGE_DIR/$PACKAGE_NAME"
install -d \
    "$PACKAGE_ROOT/DEBIAN" \
    "$PACKAGE_ROOT/usr/bin" \
    "$PACKAGE_ROOT/usr/share/applications" \
    "$PACKAGE_ROOT/usr/share/icons/hicolor/512x512/apps" \
    "$PACKAGE_ROOT/usr/share/metainfo" \
    "$PACKAGE_ROOT/usr/share/licenses/thought-breaker"

sed "s/@VERSION@/$PACKAGE_VERSION/g" \
    "$PROJECT_ROOT/packaging/debian/control.in" \
    > "$PACKAGE_ROOT/DEBIAN/control"
install -m 0755 "$PROJECT_ROOT/packaging/debian/postinst" "$PACKAGE_ROOT/DEBIAN/postinst"
install -m 0755 "$PROJECT_ROOT/thought_breaker.py" "$PACKAGE_ROOT/usr/bin/thought-breaker"
install -m 0644 \
    "$PROJECT_ROOT/data/io.github.bmondaliitb.ThoughtBreaker.desktop" \
    "$PACKAGE_ROOT/usr/share/applications/io.github.bmondaliitb.ThoughtBreaker.desktop"
install -m 0644 \
    "$PROJECT_ROOT/data/io.github.bmondaliitb.ThoughtBreaker.metainfo.xml" \
    "$PACKAGE_ROOT/usr/share/metainfo/io.github.bmondaliitb.ThoughtBreaker.metainfo.xml"
install -m 0644 \
    "$PROJECT_ROOT/data/icons/hicolor/512x512/apps/io.github.bmondaliitb.ThoughtBreaker.png" \
    "$PACKAGE_ROOT/usr/share/icons/hicolor/512x512/apps/io.github.bmondaliitb.ThoughtBreaker.png"
install -m 0644 "$PROJECT_ROOT/LICENSE" \
    "$PACKAGE_ROOT/usr/share/licenses/thought-breaker/LICENSE"

mkdir -p "$OUTPUT_DIR"
OUTPUT_PATH="$OUTPUT_DIR/${PACKAGE_NAME}_${PACKAGE_VERSION}_all.deb"
rm -f "$OUTPUT_PATH"
dpkg-deb --build --root-owner-group "$PACKAGE_ROOT" "$OUTPUT_PATH" >/dev/null
echo "Built $OUTPUT_PATH"
