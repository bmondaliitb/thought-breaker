# Thought Breaker

A small GNOME-style thought-mapping app built with Python, GTK4, and
Libadwaita. Break an idea into sticky notes, arrange them freely, and connect
related thoughts on a zoomable canvas.

The same GTK application runs on KDE Plasma; no separate Qt frontend is
needed. The desktop entry is toolkit-neutral so KDE can manage it normally.

Thought Breaker is free software released under the
[GNU General Public License v3.0 or later](LICENSE).

## Run on Linux

```bash
python3 thought_breaker.py
```

## Dependencies

Fedora:

```bash
sudo dnf install python3-gobject gtk4 libadwaita
```

Ubuntu/Debian:

```bash
sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1
```

## Run on macOS

Install the native dependencies with Homebrew:

```bash
brew install python pygobject3 gtk4 libadwaita adwaita-icon-theme
python3 thought_breaker.py
```

On macOS, the editor uses Command+S to save and Command+Z to undo.

To create a double-clickable application bundle:

```bash
./macos/build-macos.sh
open "dist/Thought Breaker.app"
```

See [macos/README.md](macos/README.md) for packaging, signing, and notarization.

## Features

- Create separate thought graphs.
- Add, edit, move, and connect sticky notes with directional dependency arrows.
- See which notes still need prerequisites and which are ready to start.
- Mark notes as todo, doing, done, or blocked.
- Automatically archive a project when its main thought is marked done.
- Choose a main thought for each graph.
- Pan and zoom across the canvas.
- Undo recent graph edits.
- Save graphs as readable Markdown files.

## Data location

- Linux: `~/.local/share/thought-breaker/`
- macOS: `~/Library/Application Support/thought-breaker/`

Active projects are stored in `graphs/`. Finished projects are moved to
`Finished Projects/`. In the sidebar, current projects appear above a divider
and finished projects appear in a read-only folder below it. The finished
projects folder is collapsed by default.

On its first macOS launch, Thought Breaker imports projects left by older
versions in `~/.local/share/thought-breaker/` and the former
`quest-graph/` data folders.

## GNOME launcher

Install the app and its desktop integration under `/usr/local`:

```bash
sudo make install PREFIX=/usr/local
```

Packagers can stage the installation by setting `DESTDIR`.

## Linux packages

The Fedora RPM recipe is in
[`packaging/fedora/thought-breaker.spec`](packaging/fedora/thought-breaker.spec).
The Ubuntu Snap Store recipe is in [`snap/snapcraft.yaml`](snap/snapcraft.yaml).

Validate the source, desktop metadata, and AppStream metadata with:

```bash
make check
```

## Install locally

Install to `/usr/local` (using `sudo` when needed):

```bash
./scripts/install.sh
```

Install only for the current user:

```bash
./scripts/install.sh --user
```

## Build a Debian package

On Debian or Ubuntu, build the package with:

```bash
./scripts/build-deb.sh
```

The package is written to `dist/thought-breaker_0.1.4_all.deb`. Install it with
`sudo apt install ./dist/thought-breaker_0.1.4_all.deb`.
