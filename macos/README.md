# macOS build

Thought Breaker uses GTK4 and Libadwaita, so its macOS build must be produced on
a Mac. PyInstaller gathers Python, GTK, Libadwaita, the Adwaita theme, and the
icon theme into a normal application bundle.

## Build a local app

Install Homebrew and the native dependencies:

```bash
brew install python pygobject3 gtk4 libadwaita adwaita-icon-theme
```

Then build:

```bash
./macos/build-macos.sh
open "dist/Thought Breaker.app"
```

The build script creates a virtual environment that can see Homebrew's
PyGObject installation, generates `ThoughtBreaker.icns`, installs PyInstaller
in that environment, and writes the app to `dist/`.

PyInstaller does not cross-compile. An Apple Silicon Mac creates an Apple
Silicon app, and an Intel Mac creates an Intel app. Build once on each
architecture if both need to be distributed.

The build also verifies that the bundle contains Pycairo and PyGObject's Cairo
integration. Without those modules the application window can open, but its
custom-drawn graph canvas cannot render.

## Sign and notarize a release

Unsigned local builds are suitable for development. Public downloads should
use an Apple Developer ID Application certificate and notarization.

Create a reusable notarytool keychain profile once:

```bash
xcrun notarytool store-credentials thought-breaker \
  --apple-id "you@example.com" \
  --team-id "YOUR_TEAM_ID" \
  --password "APP_SPECIFIC_PASSWORD"
```

Then sign and notarize:

```bash
export MACOS_CODESIGN_IDENTITY="Developer ID Application: Your Name (TEAMID)"
export MACOS_NOTARY_PROFILE="thought-breaker"
./macos/sign-and-notarize.sh
```

The resulting distribution archive is
`dist/Thought-Breaker-macOS.zip`.

Do not commit signing certificates, Apple credentials, or app-specific
passwords.
