# Quest Hours

A small GNOME-style project time tracker written in Python with GTK4 and Libadwaita.

This version adds a zoomable blocky quest scene: a forest hill, a climber, a level gate, and a progress path. The climber moves upward as your project XP grows.

## Run

```bash
python3 quest_hours.py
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

- Add projects.
- Start and stop focus sessions.
- Store project time in a local SQLite database.
- Earn XP from minutes worked.
- Level up as total time increases.
- Track daily streaks.
- See a larger zoomable blocky forest hill scene.
- Add and edit route decorations: trees, milestones, and houses.
- The climber moves toward the next level gate as you work.

## Data location

```text
~/.local/share/quest-hours/quest_hours.sqlite3
```

## GNOME launcher

Edit `quest-hours.desktop` and replace `/ABSOLUTE/PATH/TO/quest_hours.py` with the real path to `quest_hours.py`, then copy it to:

```bash
mkdir -p ~/.local/share/applications
cp quest-hours.desktop ~/.local/share/applications/
```
