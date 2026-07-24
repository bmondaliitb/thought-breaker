# Thought Breaker

A small GNOME-style thought-mapping app built with Python, GTK4, and
Libadwaita. Break an idea into sticky notes, arrange them freely, and connect
related thoughts on a zoomable canvas.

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
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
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

Edit the `Exec` and `Icon` paths in `thought-breaker.desktop` if the repository
is located elsewhere, then copy it to:

```bash
mkdir -p ~/.local/share/applications
cp thought-breaker.desktop ~/.local/share/applications/
```
