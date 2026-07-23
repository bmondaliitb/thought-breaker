# Thought Breaker

A small GNOME-style thought-mapping app built with Python, GTK4, and
Libadwaita. Break an idea into sticky notes, arrange them freely, and connect
related thoughts on a zoomable canvas.

## Run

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

## Features

- Create separate thought graphs.
- Add, edit, move, and connect sticky notes with directional dependency arrows.
- See which notes still need prerequisites and which are ready to start.
- Mark notes as todo, doing, done, or blocked.
- Choose a main thought for each graph.
- Pan and zoom across the canvas.
- Undo recent graph edits.
- Save graphs as readable Markdown files.

## Data location

```text
~/.local/share/thought-breaker/
```

## GNOME launcher

Edit `thought-breaker.desktop` and replace `/ABSOLUTE/PATH/TO` with the
repository's absolute path, then copy it to:

```bash
mkdir -p ~/.local/share/applications
cp thought-breaker.desktop ~/.local/share/applications/
```
