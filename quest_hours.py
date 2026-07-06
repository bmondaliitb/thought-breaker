#!/usr/bin/env python3
"""
Quest Hours — a small GNOME-style project time tracker.

Run:
    python3 quest_hours.py

Dependencies on Fedora:
    sudo dnf install python3-gobject gtk4 libadwaita

Dependencies on Ubuntu/Debian:
    sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
"""

from __future__ import annotations

import math
import os
import sqlite3
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402


APP_ID = "io.github.example.QuestHours"
APP_NAME = "Quest Hours"


@dataclass(frozen=True)
class Project:
    id: int
    name: str
    total_seconds: int
    session_count: int
    last_ended_at: Optional[str]


@dataclass(frozen=True)
class Session:
    project_name: str
    started_at: str
    ended_at: str
    duration_seconds: int
    note: str


class Store:
    def __init__(self) -> None:
        data_home = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
        self.app_dir = data_home / "quest-hours"
        self.app_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.app_dir / "quest_hours.sqlite3"
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.setup()

    def setup(self) -> None:
        with self.conn:
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    total_seconds INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL REFERENCES projects(id),
                    started_at TEXT NOT NULL,
                    ended_at TEXT NOT NULL,
                    duration_seconds INTEGER NOT NULL,
                    note TEXT NOT NULL DEFAULT ''
                )
                """
            )

        if not self.list_projects():
            self.add_project("My Project")

    def add_project(self, name: str) -> int:
        name = name.strip()
        if not name:
            raise ValueError("Project name cannot be empty.")
        now = datetime.now().isoformat(timespec="seconds")
        with self.conn:
            cur = self.conn.execute(
                "INSERT OR IGNORE INTO projects(name, created_at) VALUES (?, ?)",
                (name, now),
            )
            if cur.lastrowid:
                return int(cur.lastrowid)
            row = self.conn.execute("SELECT id FROM projects WHERE name = ?", (name,)).fetchone()
            return int(row["id"])

    def list_projects(self) -> list[Project]:
        rows = self.conn.execute(
            """
            SELECT
                p.id,
                p.name,
                p.total_seconds,
                COUNT(s.id) AS session_count,
                MAX(s.ended_at) AS last_ended_at
            FROM projects p
            LEFT JOIN sessions s ON s.project_id = p.id
            GROUP BY p.id
            ORDER BY p.total_seconds DESC, p.name COLLATE NOCASE
            """
        ).fetchall()
        return [
            Project(
                id=int(r["id"]),
                name=str(r["name"]),
                total_seconds=int(r["total_seconds"]),
                session_count=int(r["session_count"]),
                last_ended_at=r["last_ended_at"],
            )
            for r in rows
        ]

    def get_project(self, project_id: int) -> Optional[Project]:
        rows = [p for p in self.list_projects() if p.id == project_id]
        return rows[0] if rows else None

    def add_session(
        self,
        project_id: int,
        started_at: str,
        ended_at: str,
        duration_seconds: int,
        note: str,
    ) -> None:
        duration_seconds = max(0, int(duration_seconds))
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO sessions(project_id, started_at, ended_at, duration_seconds, note)
                VALUES (?, ?, ?, ?, ?)
                """,
                (project_id, started_at, ended_at, duration_seconds, note.strip()),
            )
            self.conn.execute(
                "UPDATE projects SET total_seconds = total_seconds + ? WHERE id = ?",
                (duration_seconds, project_id),
            )

    def recent_sessions(self, limit: int = 8) -> list[Session]:
        rows = self.conn.execute(
            """
            SELECT p.name AS project_name, s.started_at, s.ended_at, s.duration_seconds, s.note
            FROM sessions s
            JOIN projects p ON p.id = s.project_id
            ORDER BY s.ended_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            Session(
                project_name=str(r["project_name"]),
                started_at=str(r["started_at"]),
                ended_at=str(r["ended_at"]),
                duration_seconds=int(r["duration_seconds"]),
                note=str(r["note"] or ""),
            )
            for r in rows
        ]

    def total_seconds_all_projects(self) -> int:
        row = self.conn.execute("SELECT COALESCE(SUM(total_seconds), 0) AS total FROM projects").fetchone()
        return int(row["total"])

    def distinct_work_dates_desc(self) -> list[date]:
        rows = self.conn.execute(
            "SELECT DISTINCT substr(ended_at, 1, 10) AS day FROM sessions ORDER BY day DESC"
        ).fetchall()
        days: list[date] = []
        for row in rows:
            try:
                days.append(date.fromisoformat(row["day"]))
            except Exception:
                pass
        return days

    def current_streak_days(self) -> int:
        days = set(self.distinct_work_dates_desc())
        today = date.today()
        cursor = today if today in days else today - timedelta(days=1)
        streak = 0
        while cursor in days:
            streak += 1
            cursor -= timedelta(days=1)
        return streak




class BlockyQuestScene(Gtk.DrawingArea):
    """A zoomable blocky progress scene drawn with Cairo.

    The climber's position represents progress toward the next level. This keeps the
    graphics asset-free and easy to hack while still giving the app a game-like feel.
    """

    BASE_WIDTH = 920
    BASE_HEIGHT = 360
    BLOCK = 16

    def __init__(self) -> None:
        super().__init__()
        self.zoom = 1.0
        self.project_name = "Choose a project"
        self.total_seconds = 0
        self.level = 1
        self.level_fraction = 0.0
        self.running = False
        self.set_hexpand(True)
        self.set_vexpand(False)
        self.set_size_request(-1, 280)
        self.set_draw_func(self.draw)
        self.update_canvas_size()

    def set_state(
        self,
        project_name: str,
        total_seconds: int,
        level: int,
        level_fraction: float,
        running: bool,
    ) -> None:
        self.project_name = project_name
        self.total_seconds = max(0, int(total_seconds))
        self.level = max(1, int(level))
        self.level_fraction = min(1.0, max(0.0, float(level_fraction)))
        self.running = running
        self.queue_draw()

    def set_zoom(self, zoom: float) -> None:
        self.zoom = min(3.0, max(0.5, float(zoom)))
        self.update_canvas_size()
        self.queue_draw()

    def update_canvas_size(self) -> None:
        self.set_content_width(int(self.BASE_WIDTH * self.zoom))
        self.set_content_height(int(self.BASE_HEIGHT * self.zoom))

    def draw(self, _area: Gtk.DrawingArea, cr, _width: int, _height: int) -> None:
        cr.save()
        cr.scale(self.zoom, self.zoom)
        self.draw_sky(cr)
        self.draw_hill(cr)
        self.draw_forest(cr)
        self.draw_path(cr)
        self.draw_goal_gate(cr)
        self.draw_climber(cr)
        self.draw_hud(cr)
        cr.restore()

    # ---------- Drawing primitives ----------
    def color(self, cr, rgb: tuple[float, float, float]) -> None:
        cr.set_source_rgb(*rgb)

    def rect(self, cr, x: float, y: float, w: float, h: float, rgb: tuple[float, float, float]) -> None:
        self.color(cr, rgb)
        cr.rectangle(round(x), round(y), round(w), round(h))
        cr.fill()

    def outline_rect(self, cr, x: float, y: float, w: float, h: float, rgb: tuple[float, float, float]) -> None:
        self.color(cr, rgb)
        cr.rectangle(round(x) + 0.5, round(y) + 0.5, round(w), round(h))
        cr.set_line_width(2)
        cr.stroke()

    def text(self, cr, value: str, x: float, y: float, size: int, rgb: tuple[float, float, float]) -> None:
        self.color(cr, rgb)
        cr.select_font_face("Sans", 0, 1)
        cr.set_font_size(size)
        cr.move_to(x, y)
        cr.show_text(value)

    # ---------- Scene pieces ----------
    def hill_y(self, x: float) -> int:
        progress = min(1.0, max(0.0, x / (self.BASE_WIDTH - 120)))
        rise = 230 * (progress ** 0.88)
        wave = 12 * math.sin(x / 70) + 7 * math.sin(x / 34)
        y = 330 - rise + wave
        return max(80, round(y / self.BLOCK) * self.BLOCK)

    def draw_sky(self, cr) -> None:
        # Blocky vertical sky bands.
        self.rect(cr, 0, 0, self.BASE_WIDTH, self.BASE_HEIGHT, (0.50, 0.75, 0.96))
        for y, shade in [(0, 0.58), (48, 0.54), (96, 0.50), (144, 0.47)]:
            self.rect(cr, 0, y, self.BASE_WIDTH, 48, (shade, 0.78, 0.98))

        # Square sun.
        self.rect(cr, 724, 28, 56, 56, (1.00, 0.86, 0.22))
        self.rect(cr, 740, 44, 24, 24, (1.00, 0.96, 0.43))

        # Square clouds.
        for x, y in [(80, 46), (320, 34), (520, 78)]:
            self.rect(cr, x, y, 48, 18, (0.93, 0.97, 1.00))
            self.rect(cr, x + 20, y - 12, 48, 18, (0.98, 1.00, 1.00))
            self.rect(cr, x + 54, y, 38, 18, (0.90, 0.95, 1.00))

    def draw_hill(self, cr) -> None:
        block = self.BLOCK
        for x in range(-block, self.BASE_WIDTH + block, block):
            top = self.hill_y(x)
            for y in range(top, self.BASE_HEIGHT + block, block):
                # Top grass block, dirt underneath, stone near bottom.
                if y == top:
                    color = (0.25, 0.62, 0.20)
                    self.rect(cr, x, y, block, block, color)
                    self.rect(cr, x, y, block, 4, (0.43, 0.78, 0.23))
                elif y < top + 58:
                    color = (0.45, 0.27, 0.12) if ((x // block + y // block) % 2) else (0.53, 0.33, 0.16)
                    self.rect(cr, x, y, block, block, color)
                elif y > self.BASE_HEIGHT - 56:
                    color = (0.36, 0.36, 0.35) if ((x // block + y // block) % 2) else (0.28, 0.28, 0.27)
                    self.rect(cr, x, y, block, block, color)
                else:
                    color = (0.39, 0.24, 0.11) if ((x // block + y // block) % 2) else (0.47, 0.29, 0.13)
                    self.rect(cr, x, y, block, block, color)

    def draw_tree(self, cr, x: int, size: int = 1) -> None:
        block = self.BLOCK
        ground = self.hill_y(x)
        trunk_w = block * size
        trunk_h = block * 3 * size
        trunk_x = x - trunk_w / 2
        trunk_y = ground - trunk_h
        self.rect(cr, trunk_x, trunk_y, trunk_w, trunk_h, (0.34, 0.18, 0.08))
        self.rect(cr, trunk_x + trunk_w * 0.45, trunk_y, trunk_w * 0.25, trunk_h, (0.46, 0.25, 0.11))

        leaf = block * size
        leaf_color_a = (0.07, 0.36, 0.13)
        leaf_color_b = (0.11, 0.49, 0.18)
        start_y = trunk_y - leaf * 3
        pattern = [
            (-1, 0), (0, 0), (1, 0),
            (-2, 1), (-1, 1), (0, 1), (1, 1), (2, 1),
            (-1, 2), (0, 2), (1, 2),
            (0, -1),
        ]
        for i, (dx, dy) in enumerate(pattern):
            self.rect(
                cr,
                x + dx * leaf - leaf / 2,
                start_y + dy * leaf,
                leaf,
                leaf,
                leaf_color_a if i % 2 else leaf_color_b,
            )

    def draw_forest(self, cr) -> None:
        for x, size in [(70, 1), (128, 1), (206, 1), (292, 1), (376, 1), (468, 1), (580, 1), (702, 1), (805, 1)]:
            # Keep the route visible by making the nearest trees small and sparse.
            self.draw_tree(cr, x, size)

    def draw_path(self, cr) -> None:
        # Stepped path made of light dirt blocks.
        block = self.BLOCK
        for x in range(48, 826, block):
            y = self.hill_y(x) - 2
            color = (0.72, 0.52, 0.25) if (x // block) % 2 else (0.65, 0.45, 0.22)
            self.rect(cr, x, y, block, 6, color)

        # Already-climbed path glow.
        end_x = 60 + self.level_fraction * 748
        for x in range(48, int(end_x), block):
            y = self.hill_y(x) - 6
            self.rect(cr, x, y, block, 5, (0.95, 0.74, 0.18))

    def draw_goal_gate(self, cr) -> None:
        x = 820
        y = self.hill_y(x) - 64
        self.rect(cr, x, y, 12, 64, (0.43, 0.24, 0.10))
        self.rect(cr, x + 52, y, 12, 64, (0.43, 0.24, 0.10))
        self.rect(cr, x - 4, y, 72, 12, (0.54, 0.33, 0.14))
        self.rect(cr, x + 10, y - 24, 44, 24, (0.92, 0.73, 0.18))
        self.text(cr, "NEXT", x + 12, y - 7, 12, (0.16, 0.11, 0.04))

    def climber_position(self) -> tuple[float, float]:
        x = 60 + self.level_fraction * 748
        y = self.hill_y(x) - 44
        # Tiny bob while running so it feels alive.
        if self.running:
            y += math.sin(time.monotonic() * 8) * 2
        return x, y

    def draw_climber(self, cr) -> None:
        x, y = self.climber_position()
        # Shadow.
        self.rect(cr, x - 10, self.hill_y(x) - 2, 36, 6, (0.12, 0.17, 0.09))

        # Legs.
        leg_offset = 2 if self.running and int(time.monotonic() * 4) % 2 else 0
        self.rect(cr, x - 2, y + 30, 9, 17 + leg_offset, (0.10, 0.20, 0.52))
        self.rect(cr, x + 11, y + 30 + leg_offset, 9, 17 - leg_offset, (0.10, 0.20, 0.52))

        # Body and arms.
        self.rect(cr, x - 4, y + 14, 28, 22, (0.12, 0.48, 0.72))
        self.rect(cr, x - 12, y + 16 + leg_offset, 8, 18, (0.74, 0.55, 0.39))
        self.rect(cr, x + 24, y + 16 - leg_offset, 8, 18, (0.74, 0.55, 0.39))

        # Head, hair, face.
        self.rect(cr, x, y, 20, 20, (0.78, 0.59, 0.43))
        self.rect(cr, x, y, 20, 5, (0.19, 0.11, 0.05))
        self.rect(cr, x + 4, y + 9, 4, 4, (0.06, 0.06, 0.06))
        self.rect(cr, x + 14, y + 9, 4, 4, (0.06, 0.06, 0.06))
        self.rect(cr, x + 7, y + 16, 8, 2, (0.22, 0.08, 0.06))

        # Pickaxe / staff.
        self.rect(cr, x + 30, y + 2, 4, 38, (0.39, 0.24, 0.10))
        self.rect(cr, x + 22, y + 0, 24, 5, (0.70, 0.70, 0.68))

        self.outline_rect(cr, x, y, 20, 20, (0.08, 0.06, 0.04))
        self.outline_rect(cr, x - 4, y + 14, 28, 22, (0.04, 0.12, 0.16))

    def draw_hud(self, cr) -> None:
        # Pixel panel at the top-left.
        self.rect(cr, 18, 18, 260, 72, (0.08, 0.10, 0.11))
        self.rect(cr, 22, 22, 252, 64, (0.18, 0.24, 0.27))
        project = self.project_name if len(self.project_name) <= 24 else self.project_name[:21] + "..."
        self.text(cr, project, 36, 46, 16, (0.94, 0.98, 1.00))
        self.text(cr, f"Level {self.level} mountain", 36, 70, 14, (0.96, 0.81, 0.25))

        hours = self.total_seconds / 3600
        self.rect(cr, 320, 22, 240, 28, (0.08, 0.10, 0.11))
        self.rect(cr, 324, 26, 232 * self.level_fraction, 20, (0.95, 0.72, 0.17))
        self.outline_rect(cr, 320, 22, 240, 28, (0.03, 0.04, 0.04))
        self.text(cr, f"{hours:.1f} total hours", 326, 72, 14, (0.08, 0.10, 0.11))

        if self.running:
            self.text(cr, "LIVE QUEST", 796, 34, 14, (0.15, 0.08, 0.05))
            self.rect(cr, 776, 18, 12, 12, (0.94, 0.20, 0.12))


class QuestHoursWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title=APP_NAME)
        self.set_default_size(980, 650)

        self.store = Store()
        self.current_project_id: Optional[int] = None
        self.running = False
        self.session_start_wall: Optional[datetime] = None
        self.session_start_monotonic: Optional[float] = None
        self.timer_id: Optional[int] = None
        self.goal_notified = False
        self.project_rows: dict[int, Gtk.ListBoxRow] = {}

        self.build_ui()
        self.refresh_all(select_first=True)

    # ---------- UI ----------
    def build_ui(self) -> None:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_content(outer)

        header = Adw.HeaderBar()
        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        title = Gtk.Label(label=APP_NAME)
        title.add_css_class("heading")
        subtitle = Gtk.Label(label="Turn your project hours into levels.")
        subtitle.add_css_class("dim-label")
        title_box.append(title)
        title_box.append(subtitle)
        header.set_title_widget(title_box)
        outer.append(header)

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        outer.append(paned)

        # Left side: project launcher/list
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        left.set_margin_top(16)
        left.set_margin_bottom(16)
        left.set_margin_start(16)
        left.set_margin_end(12)
        left.set_size_request(300, -1)
        paned.set_start_child(left)

        new_project_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.project_entry = Gtk.Entry()
        self.project_entry.set_placeholder_text("New project name")
        self.project_entry.connect("activate", self.on_add_project)
        add_button = Gtk.Button(label="Add")
        add_button.connect("clicked", self.on_add_project)
        new_project_box.append(self.project_entry)
        new_project_box.append(add_button)
        left.append(new_project_box)

        self.project_list = Gtk.ListBox()
        self.project_list.add_css_class("boxed-list")
        self.project_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.project_list.connect("row-selected", self.on_project_selected)
        project_scroll = Gtk.ScrolledWindow()
        project_scroll.set_vexpand(True)
        project_scroll.set_child(self.project_list)
        left.append(project_scroll)

        self.db_label = Gtk.Label(label=f"Data: {self.store.db_path}")
        self.db_label.add_css_class("dim-label")
        self.db_label.set_wrap(True)
        self.db_label.set_xalign(0)
        left.append(self.db_label)

        # Right side: active quest and history
        right_scroll = Gtk.ScrolledWindow()
        paned.set_end_child(right_scroll)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        right.set_margin_top(20)
        right.set_margin_bottom(20)
        right.set_margin_start(12)
        right.set_margin_end(20)
        right_scroll.set_child(right)

        self.project_title = Gtk.Label(label="Choose a project")
        self.project_title.add_css_class("title-1")
        self.project_title.set_xalign(0)
        right.append(self.project_title)

        stats_grid = Gtk.Grid(column_spacing=12, row_spacing=12)
        stats_grid.set_column_homogeneous(True)
        right.append(stats_grid)

        self.total_card = self.make_stat_card("Total", "0m")
        self.level_card = self.make_stat_card("Level", "1")
        self.streak_card = self.make_stat_card("Streak", "0 days")
        stats_grid.attach(self.total_card, 0, 0, 1, 1)
        stats_grid.attach(self.level_card, 1, 0, 1, 1)
        stats_grid.attach(self.streak_card, 2, 0, 1, 1)

        self.level_progress_label = Gtk.Label(label="0 XP to next level")
        self.level_progress_label.set_xalign(0)
        right.append(self.level_progress_label)
        self.level_progress = Gtk.ProgressBar()
        right.append(self.level_progress)

        world_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        world_card.add_css_class("card")
        world_card.set_hexpand(True)
        right.append(world_card)

        world_header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        world_header.set_margin_top(10)
        world_header.set_margin_bottom(0)
        world_header.set_margin_start(12)
        world_header.set_margin_end(12)
        world_title = Gtk.Label(label="Quest World")
        world_title.add_css_class("title-3")
        world_title.set_xalign(0)
        world_title.set_hexpand(True)
        self.zoom_label = Gtk.Label(label="100%")
        self.zoom_label.add_css_class("dim-label")
        zoom_out = Gtk.Button(label="−")
        zoom_out.set_tooltip_text("Zoom out")
        zoom_out.connect("clicked", self.on_zoom_out)
        zoom_reset = Gtk.Button(label="Reset")
        zoom_reset.set_tooltip_text("Reset zoom")
        zoom_reset.connect("clicked", self.on_zoom_reset)
        zoom_in = Gtk.Button(label="+")
        zoom_in.set_tooltip_text("Zoom in")
        zoom_in.connect("clicked", self.on_zoom_in)
        world_header.append(world_title)
        world_header.append(self.zoom_label)
        world_header.append(zoom_out)
        world_header.append(zoom_reset)
        world_header.append(zoom_in)
        world_card.append(world_header)

        world_hint = Gtk.Label(label="The climber moves up the forest hill as your project XP grows.")
        world_hint.set_margin_start(12)
        world_hint.set_margin_end(12)
        world_hint.set_xalign(0)
        world_hint.add_css_class("dim-label")
        world_card.append(world_hint)

        self.quest_scene = BlockyQuestScene()
        self.quest_scene_scroller = Gtk.ScrolledWindow()
        self.quest_scene_scroller.set_min_content_height(280)
        self.quest_scene_scroller.set_max_content_height(420)
        self.quest_scene_scroller.set_margin_start(12)
        self.quest_scene_scroller.set_margin_end(12)
        self.quest_scene_scroller.set_margin_bottom(12)
        self.quest_scene_scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self.quest_scene_scroller.set_child(self.quest_scene)
        world_card.append(self.quest_scene_scroller)

        timer_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        timer_card.add_css_class("card")
        timer_card.set_margin_top(4)
        timer_card.set_margin_bottom(4)
        timer_card.set_margin_start(0)
        timer_card.set_margin_end(0)
        timer_card.set_hexpand(True)
        timer_card.set_vexpand(False)
        timer_card.set_size_request(-1, 160)
        right.append(timer_card)

        self.timer_label = Gtk.Label()
        self.timer_label.set_markup('<span font_family="monospace" size="xx-large" weight="bold">00:00:00</span>')
        self.timer_label.set_margin_top(18)
        timer_card.append(self.timer_label)

        goal_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        goal_box.set_halign(Gtk.Align.CENTER)
        goal_label = Gtk.Label(label="Quest goal")
        self.goal_spin = Gtk.SpinButton.new_with_range(5, 240, 5)
        self.goal_spin.set_value(50)
        min_label = Gtk.Label(label="minutes")
        goal_box.append(goal_label)
        goal_box.append(self.goal_spin)
        goal_box.append(min_label)
        timer_card.append(goal_box)

        self.session_progress = Gtk.ProgressBar()
        self.session_progress.set_margin_start(18)
        self.session_progress.set_margin_end(18)
        timer_card.append(self.session_progress)

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        controls.set_halign(Gtk.Align.CENTER)
        self.start_button = Gtk.Button(label="Start Quest")
        self.start_button.add_css_class("suggested-action")
        self.start_button.connect("clicked", self.on_start)
        self.stop_button = Gtk.Button(label="Stop & Save")
        self.stop_button.add_css_class("destructive-action")
        self.stop_button.connect("clicked", self.on_stop)
        self.stop_button.set_sensitive(False)
        controls.append(self.start_button)
        controls.append(self.stop_button)
        timer_card.append(controls)

        self.motivation_label = Gtk.Label(label="Pick a quest. Press Start. Make the number go up.")
        self.motivation_label.set_wrap(True)
        self.motivation_label.add_css_class("dim-label")
        timer_card.append(self.motivation_label)

        note_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        note_label = Gtk.Label(label="Optional session note")
        note_label.set_xalign(0)
        self.note_entry = Gtk.Entry()
        self.note_entry.set_placeholder_text("What did you work on?")
        note_box.append(note_label)
        note_box.append(self.note_entry)
        right.append(note_box)

        recent_title = Gtk.Label(label="Recent sessions")
        recent_title.add_css_class("title-3")
        recent_title.set_xalign(0)
        right.append(recent_title)

        self.sessions_list = Gtk.ListBox()
        self.sessions_list.add_css_class("boxed-list")
        self.sessions_list.set_selection_mode(Gtk.SelectionMode.NONE)
        right.append(self.sessions_list)

    def make_stat_card(self, title: str, value: str) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.add_css_class("card")
        box.set_margin_top(0)
        box.set_margin_bottom(0)
        box.set_margin_start(0)
        box.set_margin_end(0)
        title_label = Gtk.Label(label=title)
        title_label.add_css_class("dim-label")
        title_label.set_xalign(0)
        value_label = Gtk.Label(label=value)
        value_label.add_css_class("title-2")
        value_label.set_xalign(0)
        value_label.set_margin_bottom(8)
        value_label.set_margin_start(12)
        value_label.set_margin_end(12)
        value_label.set_margin_top(0)
        title_label.set_margin_top(8)
        title_label.set_margin_start(12)
        title_label.set_margin_end(12)
        box.append(title_label)
        box.append(value_label)
        box.value_label = value_label  # type: ignore[attr-defined]
        return box

    # ---------- Events ----------
    def on_add_project(self, *_args) -> None:
        name = self.project_entry.get_text().strip()
        if not name:
            return
        try:
            project_id = self.store.add_project(name)
        except Exception as exc:
            self.motivation_label.set_text(f"Could not add project: {exc}")
            return
        self.project_entry.set_text("")
        self.refresh_all()
        self.select_project(project_id)

    def on_project_selected(self, _listbox: Gtk.ListBox, row: Optional[Gtk.ListBoxRow]) -> None:
        if row is None or self.running:
            return
        project_id = getattr(row, "project_id", None)
        if isinstance(project_id, int):
            self.current_project_id = project_id
            self.update_project_details()

    def on_start(self, _button: Gtk.Button) -> None:
        if self.running:
            return
        if self.current_project_id is None:
            self.motivation_label.set_text("Create or select a project first.")
            return

        self.running = True
        self.goal_notified = False
        self.session_start_wall = datetime.now()
        self.session_start_monotonic = time.monotonic()
        self.timer_id = GLib.timeout_add_seconds(1, self.on_tick)
        self.project_list.set_sensitive(False)
        self.project_entry.set_sensitive(False)
        self.start_button.set_sensitive(False)
        self.stop_button.set_sensitive(True)
        self.motivation_label.set_text("Quest started. Stay in the dungeon until the timer earns you XP.")
        self.on_tick()

    def on_stop(self, _button: Gtk.Button) -> None:
        self.stop_running_session(save=True)

    def on_tick(self) -> bool:
        if not self.running or self.session_start_monotonic is None:
            return False
        elapsed = int(time.monotonic() - self.session_start_monotonic)
        self.update_timer(elapsed)

        goal_seconds = int(self.goal_spin.get_value()) * 60
        if goal_seconds > 0:
            self.session_progress.set_fraction(min(1.0, elapsed / goal_seconds))
            remaining = max(0, goal_seconds - elapsed)
            if elapsed >= goal_seconds and not self.goal_notified:
                self.goal_notified = True
                self.motivation_label.set_text("Quest complete! You can stop now, or keep farming bonus XP.")
                self.notify_goal_complete()
            elif not self.goal_notified:
                self.motivation_label.set_text(f"{format_duration_short(remaining)} until this quest goal is complete.")
        return True

    def close_request(self, *_args) -> bool:
        # Save a running session on close, so accidental window closes do not erase progress.
        self.stop_running_session(save=True)
        return False

    def stop_running_session(self, save: bool) -> None:
        if not self.running:
            return
        elapsed = 0
        if self.session_start_monotonic is not None:
            elapsed = int(time.monotonic() - self.session_start_monotonic)

        if self.timer_id is not None:
            GLib.source_remove(self.timer_id)
            self.timer_id = None

        if save and elapsed > 0 and self.current_project_id is not None and self.session_start_wall is not None:
            started = self.session_start_wall.isoformat(timespec="seconds")
            ended = datetime.now().isoformat(timespec="seconds")
            self.store.add_session(
                self.current_project_id,
                started,
                ended,
                elapsed,
                self.note_entry.get_text(),
            )
            self.motivation_label.set_text(f"Saved {format_duration_short(elapsed)}. XP gained: {elapsed // 60}.")
        else:
            self.motivation_label.set_text("Session stopped.")

        self.running = False
        self.session_start_wall = None
        self.session_start_monotonic = None
        self.note_entry.set_text("")
        self.project_list.set_sensitive(True)
        self.project_entry.set_sensitive(True)
        self.start_button.set_sensitive(True)
        self.stop_button.set_sensitive(False)
        self.update_timer(0)
        self.session_progress.set_fraction(0.0)
        self.refresh_all()

    def notify_goal_complete(self) -> None:
        app = self.get_application()
        if app is None:
            return
        notification = Gio.Notification.new("Quest complete")
        notification.set_body("Your planned focus session is done. Save it or keep going for bonus XP.")
        app.send_notification(None, notification)

    def on_zoom_in(self, _button: Gtk.Button) -> None:
        self.quest_scene.set_zoom(self.quest_scene.zoom * 1.25)
        self.update_zoom_label()

    def on_zoom_out(self, _button: Gtk.Button) -> None:
        self.quest_scene.set_zoom(self.quest_scene.zoom / 1.25)
        self.update_zoom_label()

    def on_zoom_reset(self, _button: Gtk.Button) -> None:
        self.quest_scene.set_zoom(1.0)
        self.update_zoom_label()

    def update_zoom_label(self) -> None:
        self.zoom_label.set_text(f"{round(self.quest_scene.zoom * 100)}%")

    # ---------- Refresh ----------
    def refresh_all(self, select_first: bool = False) -> None:
        self.refresh_projects()
        if select_first and self.current_project_id is None:
            projects = self.store.list_projects()
            if projects:
                self.current_project_id = projects[0].id
        if self.current_project_id is not None:
            self.select_project(self.current_project_id)
        self.update_project_details()
        self.refresh_sessions()

    def refresh_projects(self) -> None:
        while child := self.project_list.get_first_child():
            self.project_list.remove(child)
        self.project_rows.clear()

        for project in self.store.list_projects():
            row = Gtk.ListBoxRow()
            row.project_id = project.id  # type: ignore[attr-defined]
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            box.set_margin_top(10)
            box.set_margin_bottom(10)
            box.set_margin_start(12)
            box.set_margin_end(12)
            name = Gtk.Label(label=project.name)
            name.set_hexpand(True)
            name.set_xalign(0)
            total = Gtk.Label(label=format_duration_short(project.total_seconds))
            total.add_css_class("dim-label")
            box.append(name)
            box.append(total)
            row.set_child(box)
            self.project_list.append(row)
            self.project_rows[project.id] = row

    def select_project(self, project_id: int) -> None:
        row = self.project_rows.get(project_id)
        if row is not None:
            self.project_list.select_row(row)
            self.current_project_id = project_id

    def update_project_details(self) -> None:
        if self.current_project_id is None:
            return
        project = self.store.get_project(self.current_project_id)
        if project is None:
            return

        self.project_title.set_text(project.name)
        total_seconds = project.total_seconds
        if self.running and self.session_start_monotonic is not None:
            total_seconds += int(time.monotonic() - self.session_start_monotonic)

        self.total_card.value_label.set_text(format_duration_short(total_seconds))  # type: ignore[attr-defined]

        xp = total_seconds // 60
        level, previous_xp, next_xp = level_from_xp(xp)
        self.level_card.value_label.set_text(str(level))  # type: ignore[attr-defined]
        span = max(1, next_xp - previous_xp)
        level_fraction = min(1.0, max(0.0, (xp - previous_xp) / span))
        self.level_progress.set_fraction(level_fraction)
        self.level_progress_label.set_text(f"{max(0, next_xp - xp)} XP to level {level + 1}")
        self.quest_scene.set_state(project.name, total_seconds, level, level_fraction, self.running)

        streak = self.store.current_streak_days()
        self.streak_card.value_label.set_text(f"{streak} day{'s' if streak != 1 else ''}")  # type: ignore[attr-defined]

    def refresh_sessions(self) -> None:
        while child := self.sessions_list.get_first_child():
            self.sessions_list.remove(child)

        sessions = self.store.recent_sessions(limit=10)
        if not sessions:
            row = Gtk.ListBoxRow()
            label = Gtk.Label(label="No sessions yet. Start your first quest.")
            label.set_margin_top(12)
            label.set_margin_bottom(12)
            label.set_margin_start(12)
            label.set_margin_end(12)
            label.add_css_class("dim-label")
            row.set_child(label)
            self.sessions_list.append(row)
            return

        for session in sessions:
            row = Gtk.ListBoxRow()
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            box.set_margin_top(8)
            box.set_margin_bottom(8)
            box.set_margin_start(12)
            box.set_margin_end(12)
            top = Gtk.Label(label=f"{session.project_name} · {format_duration_short(session.duration_seconds)}")
            top.set_xalign(0)
            top.add_css_class("heading")
            when = human_datetime(session.ended_at)
            sub = Gtk.Label(label=when)
            sub.set_xalign(0)
            sub.add_css_class("dim-label")
            box.append(top)
            box.append(sub)
            if session.note:
                note = Gtk.Label(label=session.note)
                note.set_xalign(0)
                note.set_wrap(True)
                box.append(note)
            row.set_child(box)
            self.sessions_list.append(row)

    def update_timer(self, seconds: int) -> None:
        self.timer_label.set_markup(
            f'<span font_family="monospace" size="xx-large" weight="bold">{format_hms(seconds)}</span>'
        )
        self.update_project_details()


class QuestHoursApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_activate(self) -> None:
        window = self.props.active_window
        if window is None:
            window = QuestHoursWindow(self)
            window.connect("close-request", window.close_request)
        window.present()


# ---------- Helpers ----------
def level_from_xp(xp: int) -> tuple[int, int, int]:
    """Return (level, previous_level_xp, next_level_xp). XP is minutes worked."""
    xp = max(0, xp)
    level = int(math.sqrt(xp / 30)) + 1
    previous_xp = 30 * (level - 1) ** 2
    next_xp = 30 * level**2
    return level, previous_xp, next_xp


def format_hms(seconds: int) -> str:
    seconds = max(0, int(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def format_duration_short(seconds: int) -> str:
    seconds = max(0, int(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes = remainder // 60
    if hours and minutes:
        return f"{hours}h {minutes}m"
    if hours:
        return f"{hours}h"
    if minutes:
        return f"{minutes}m"
    return f"{seconds}s"


def human_datetime(value: str) -> str:
    try:
        dt = datetime.fromisoformat(value)
    except Exception:
        return value
    today = date.today()
    if dt.date() == today:
        day = "Today"
    elif dt.date() == today - timedelta(days=1):
        day = "Yesterday"
    else:
        day = dt.strftime("%Y-%m-%d")
    return f"{day} at {dt.strftime('%H:%M')}"


def main() -> int:
    app = QuestHoursApp()
    return app.run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
