# -*- mode: python ; coding: utf-8 -*-

import plistlib
from pathlib import Path


# SPEC is the full path to this file. Its parent is macos/, so one more parent
# is the repository root. Using SPEC avoids ambiguity in SPECPATH, which is
# already the directory containing the spec file.
PROJECT_ROOT = Path(SPEC).resolve().parent.parent
APP_NAME = "Thought Breaker"
APP_ID = "io.github.bmondaliitb.ThoughtBreaker"
APP_VERSION = "0.1.3"
ICON_PATH = PROJECT_ROOT / "build" / "macos" / "ThoughtBreaker.icns"

if not ICON_PATH.exists():
    raise SystemExit(
        f"The macOS icon is missing at {ICON_PATH}. "
        "Run ./macos/create-icns.sh before PyInstaller."
    )

with (PROJECT_ROOT / "macos" / "Info.plist").open("rb") as plist_file:
    INFO_PLIST = plistlib.load(plist_file)


a = Analysis(
    [str(PROJECT_ROOT / "thought_breaker.py")],
    pathex=[str(PROJECT_ROOT)],
    binaries=[],
    datas=[],
    # Gtk.DrawingArea passes a cairo.Context through PyGObject's dynamically
    # loaded foreign marshaler. PyInstaller cannot infer either import.
    hiddenimports=["cairo", "gi._gi_cairo"],
    hookspath=[],
    hooksconfig={
        "gi": {
            "icons": ["Adwaita"],
            "themes": ["Adwaita"],
            "languages": ["en"],
            "module-versions": {
                "Gdk": "4.0",
                "Gtk": "4.0",
            },
        },
    },
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

collection = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=APP_NAME,
)

app = BUNDLE(
    collection,
    name=f"{APP_NAME}.app",
    icon=str(ICON_PATH),
    bundle_identifier=APP_ID,
    version=APP_VERSION,
    info_plist=INFO_PLIST,
)
