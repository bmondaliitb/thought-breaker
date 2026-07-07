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

import hashlib
import json
import math
import os
import sqlite3
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402


APP_ID = "io.github.example.QuestHours"
APP_NAME = "Quest Hours"
DEFAULT_WINDOW_WIDTH = 980
DEFAULT_WINDOW_HEIGHT = 650
RGB = tuple[float, float, float]


@dataclass(frozen=True)
class Project:
    id: int
    name: str
    total_seconds: int
    session_count: int
    last_ended_at: Optional[str]
    finished_at: Optional[str]


@dataclass(frozen=True)
class Session:
    id: int
    project_id: int
    project_name: str
    name: str
    started_at: str
    ended_at: str
    duration_seconds: int


@dataclass(frozen=True)
class DayTotal:
    day: str
    total_seconds: int


@dataclass(frozen=True)
class SessionMilestone:
    name: str
    total_seconds: int


@dataclass(frozen=True)
class MapObject:
    id: int
    project_id: int
    kind: str
    label: str
    route_fraction: float


@dataclass(frozen=True)
class TerrainProfile:
    biome_name: str
    vegetation: str
    difficulty_name: str
    difficulty_rank: int
    seed: int
    rise: float
    curve: float
    wave_a: float
    wave_b: float
    sky_top: RGB
    sky_mid: RGB
    sky_low: RGB
    sun: RGB
    cloud: RGB
    surface: RGB
    surface_highlight: RGB
    earth_a: RGB
    earth_b: RGB
    deep_a: RGB
    deep_b: RGB
    path_a: RGB
    path_b: RGB
    path_glow: RGB
    trunk: RGB
    trunk_highlight: RGB
    foliage_a: RGB
    foliage_b: RGB
    obstacle_a: RGB
    obstacle_b: RGB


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
                    created_at TEXT NOT NULL,
                    finished_at TEXT
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL REFERENCES projects(id),
                    name TEXT NOT NULL DEFAULT '',
                    started_at TEXT NOT NULL,
                    ended_at TEXT NOT NULL,
                    duration_seconds INTEGER NOT NULL
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS app_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS map_objects (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL REFERENCES projects(id),
                    kind TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    route_fraction REAL NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )

            columns = {
                str(row["name"])
                for row in self.conn.execute("PRAGMA table_info(projects)").fetchall()
            }
            if "finished_at" not in columns:
                self.conn.execute("ALTER TABLE projects ADD COLUMN finished_at TEXT")
            session_columns = {
                str(row["name"])
                for row in self.conn.execute("PRAGMA table_info(sessions)").fetchall()
            }
            if "name" not in session_columns:
                self.conn.execute("ALTER TABLE sessions ADD COLUMN name TEXT NOT NULL DEFAULT ''")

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

    def list_projects(self, status_filter: str = "all") -> list[Project]:
        where = ""
        if status_filter == "active":
            where = "WHERE p.finished_at IS NULL"
        elif status_filter == "finished":
            where = "WHERE p.finished_at IS NOT NULL"
        rows = self.conn.execute(
            f"""
            SELECT
                p.id,
                p.name,
                p.total_seconds,
                p.finished_at,
                COUNT(s.id) AS session_count,
                MAX(s.ended_at) AS last_ended_at
            FROM projects p
            LEFT JOIN sessions s ON s.project_id = p.id
            {where}
            GROUP BY p.id
            ORDER BY p.finished_at IS NOT NULL, p.total_seconds DESC, p.name COLLATE NOCASE
            """
        ).fetchall()
        return [
            Project(
                id=int(r["id"]),
                name=str(r["name"]),
                total_seconds=int(r["total_seconds"]),
                session_count=int(r["session_count"]),
                last_ended_at=r["last_ended_at"],
                finished_at=r["finished_at"],
            )
            for r in rows
        ]

    def get_project(self, project_id: int) -> Optional[Project]:
        rows = [p for p in self.list_projects(status_filter="all") if p.id == project_id]
        return rows[0] if rows else None

    def rename_project(self, project_id: int, name: str) -> None:
        name = name.strip()
        if not name:
            raise ValueError("Project name cannot be empty.")
        with self.conn:
            self.conn.execute("UPDATE projects SET name = ? WHERE id = ?", (name, project_id))

    def set_project_finished(self, project_id: int, finished: bool) -> None:
        finished_at = datetime.now().isoformat(timespec="seconds") if finished else None
        with self.conn:
            self.conn.execute("UPDATE projects SET finished_at = ? WHERE id = ?", (finished_at, project_id))

    def delete_project(self, project_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM sessions WHERE project_id = ?", (project_id,))
            self.conn.execute("DELETE FROM map_objects WHERE project_id = ?", (project_id,))
            self.conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))

    def map_objects(self, project_id: int) -> list[MapObject]:
        rows = self.conn.execute(
            """
            SELECT id, project_id, kind, label, route_fraction
            FROM map_objects
            WHERE project_id = ?
            ORDER BY route_fraction, id
            """,
            (project_id,),
        ).fetchall()
        return [
            MapObject(
                id=int(row["id"]),
                project_id=int(row["project_id"]),
                kind=str(row["kind"]),
                label=str(row["label"] or ""),
                route_fraction=min(0.98, max(0.02, float(row["route_fraction"]))),
            )
            for row in rows
        ]

    def get_map_object(self, object_id: int) -> Optional[MapObject]:
        row = self.conn.execute(
            """
            SELECT id, project_id, kind, label, route_fraction
            FROM map_objects
            WHERE id = ?
            """,
            (object_id,),
        ).fetchone()
        if row is None:
            return None
        return MapObject(
            id=int(row["id"]),
            project_id=int(row["project_id"]),
            kind=str(row["kind"]),
            label=str(row["label"] or ""),
            route_fraction=min(0.98, max(0.02, float(row["route_fraction"]))),
        )

    def add_map_object(self, project_id: int, kind: str, label: str, route_fraction: float) -> int:
        kind = kind if kind in {"tree", "milestone", "house"} else "milestone"
        now = datetime.now().isoformat(timespec="seconds")
        with self.conn:
            cur = self.conn.execute(
                """
                INSERT INTO map_objects(project_id, kind, label, route_fraction, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (project_id, kind, label.strip(), min(0.98, max(0.02, float(route_fraction))), now),
            )
            return int(cur.lastrowid)

    def update_map_object(self, object_id: int, kind: str, label: str, route_fraction: float) -> None:
        kind = kind if kind in {"tree", "milestone", "house"} else "milestone"
        with self.conn:
            self.conn.execute(
                """
                UPDATE map_objects
                SET kind = ?, label = ?, route_fraction = ?
                WHERE id = ?
                """,
                (kind, label.strip(), min(0.98, max(0.02, float(route_fraction))), object_id),
            )

    def delete_map_object(self, object_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM map_objects WHERE id = ?", (object_id,))

    def add_session(
        self,
        project_id: int,
        name: str,
        started_at: str,
        ended_at: str,
        duration_seconds: int,
    ) -> None:
        duration_seconds = max(0, int(duration_seconds))
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO sessions(project_id, name, started_at, ended_at, duration_seconds)
                VALUES (?, ?, ?, ?, ?)
                """,
                (project_id, name.strip(), started_at, ended_at, duration_seconds),
            )
            self.conn.execute(
                "UPDATE projects SET total_seconds = total_seconds + ? WHERE id = ?",
                (duration_seconds, project_id),
            )

    def update_session(self, session_id: int, name: str, duration_seconds: int) -> None:
        duration_seconds = max(0, int(duration_seconds))
        with self.conn:
            row = self.conn.execute(
                "SELECT project_id, duration_seconds FROM sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                return
            old_duration = int(row["duration_seconds"])
            delta = duration_seconds - old_duration
            self.conn.execute(
                "UPDATE sessions SET name = ?, duration_seconds = ? WHERE id = ?",
                (name.strip(), duration_seconds, session_id),
            )
            self.conn.execute(
                "UPDATE projects SET total_seconds = MAX(0, total_seconds + ?) WHERE id = ?",
                (delta, int(row["project_id"])),
            )

    def delete_session(self, session_id: int) -> None:
        with self.conn:
            row = self.conn.execute(
                "SELECT project_id, duration_seconds FROM sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                return
            self.conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            self.conn.execute(
                "UPDATE projects SET total_seconds = MAX(0, total_seconds - ?) WHERE id = ?",
                (int(row["duration_seconds"]), int(row["project_id"])),
            )

    def recent_sessions(self, limit: int = 8) -> list[Session]:
        rows = self.conn.execute(
            """
            SELECT
                s.id,
                s.project_id,
                p.name AS project_name,
                s.name,
                s.started_at,
                s.ended_at,
                s.duration_seconds
            FROM sessions s
            JOIN projects p ON p.id = s.project_id
            ORDER BY s.ended_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            Session(
                id=int(r["id"]),
                project_id=int(r["project_id"]),
                project_name=str(r["project_name"]),
                name=str(r["name"] or ""),
                started_at=str(r["started_at"]),
                ended_at=str(r["ended_at"]),
                duration_seconds=int(r["duration_seconds"]),
            )
            for r in rows
        ]

    def session_milestones(self, project_id: int) -> list[SessionMilestone]:
        rows = self.conn.execute(
            """
            SELECT name, duration_seconds
            FROM sessions
            WHERE project_id = ?
            ORDER BY ended_at, id
            """,
            (project_id,),
        ).fetchall()
        milestones: list[SessionMilestone] = []
        cumulative = 0
        for row in rows:
            cumulative += int(row["duration_seconds"])
            name = str(row["name"] or "").strip()
            if name:
                milestones.append(SessionMilestone(name=name, total_seconds=cumulative))
        return milestones

    def day_totals(self, limit: int = 7) -> list[DayTotal]:
        rows = self.conn.execute(
            """
            SELECT substr(ended_at, 1, 10) AS day, SUM(duration_seconds) AS total
            FROM sessions
            GROUP BY day
            ORDER BY day DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            DayTotal(day=str(r["day"]), total_seconds=int(r["total"] or 0))
            for r in rows
        ]

    def get_setting(self, key: str, default: str) -> str:
        row = self.conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row is not None else default

    def set_setting(self, key: str, value: str) -> None:
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO app_settings(key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )

    def save_pending_session(self, payload: dict[str, object]) -> None:
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO app_state(key, value) VALUES ('pending_session', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (json.dumps(payload),),
            )

    def load_pending_session(self) -> Optional[dict[str, object]]:
        row = self.conn.execute("SELECT value FROM app_state WHERE key = 'pending_session'").fetchone()
        if row is None:
            return None
        try:
            value = json.loads(str(row["value"]))
        except Exception:
            return None
        return value if isinstance(value, dict) else None

    def clear_pending_session(self) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM app_state WHERE key = 'pending_session'")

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

    BASE_WIDTH = 2600
    BASE_HEIGHT = 520
    BLOCK = 16
    ROUTE_START_X = 72
    ROUTE_END_MARGIN = 148

    def __init__(self) -> None:
        super().__init__()
        self.zoom = 1.0
        self.difficulty_hours_per_tier = 5
        self.difficulty_levels_per_tier = 3
        self.project_name = "Choose a project"
        self.terrain_key = terrain_profile_key(
            self.project_name,
            0,
            1,
            self.difficulty_hours_per_tier,
            self.difficulty_levels_per_tier,
        )
        self.terrain = terrain_profile_for_label(
            self.project_name,
            0,
            1,
            self.difficulty_hours_per_tier,
            self.difficulty_levels_per_tier,
        )
        self.total_seconds = 0
        self.level = 1
        self.level_fraction = 0.0
        self.running = False
        self.session_milestones: list[SessionMilestone] = []
        self.active_session_milestone: Optional[SessionMilestone] = None
        self.map_objects: list[MapObject] = []
        self.selected_map_object_id: Optional[int] = None
        self.map_clicked: Optional[Callable[[float, float], None]] = None
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_size_request(-1, 420)
        self.set_draw_func(self.draw)
        click = Gtk.GestureClick()
        click.set_button(1)
        click.connect("pressed", self.on_click)
        self.add_controller(click)
        self.update_canvas_size()

    def set_state(
        self,
        project_name: str,
        total_seconds: int,
        level: int,
        level_fraction: float,
        running: bool,
        session_milestones: Optional[list[SessionMilestone]] = None,
        active_session_milestone: Optional[SessionMilestone] = None,
        map_objects: Optional[list[MapObject]] = None,
        selected_map_object_id: Optional[int] = None,
    ) -> None:
        total_seconds = max(0, int(total_seconds))
        level = max(1, int(level))
        terrain_key = terrain_profile_key(
            project_name,
            total_seconds,
            level,
            self.difficulty_hours_per_tier,
            self.difficulty_levels_per_tier,
        )
        if terrain_key != self.terrain_key:
            self.terrain_key = terrain_key
            self.terrain = terrain_profile_for_label(
                project_name,
                total_seconds,
                level,
                self.difficulty_hours_per_tier,
                self.difficulty_levels_per_tier,
            )
        self.project_name = project_name
        self.total_seconds = total_seconds
        self.level = level
        self.level_fraction = min(1.0, max(0.0, float(level_fraction)))
        self.running = running
        self.session_milestones = list(session_milestones or [])
        self.active_session_milestone = active_session_milestone
        self.map_objects = list(map_objects or [])
        self.selected_map_object_id = selected_map_object_id
        self.queue_draw()

    def set_zoom(self, zoom: float) -> None:
        self.zoom = min(3.0, max(0.18, float(zoom)))
        self.update_canvas_size()
        self.queue_draw()

    def set_difficulty_scaling(self, hours_per_tier: int, levels_per_tier: int) -> None:
        self.difficulty_hours_per_tier = max(1, int(hours_per_tier))
        self.difficulty_levels_per_tier = max(1, int(levels_per_tier))
        self.terrain_key = ("", -1, -1, -1, -1)
        self.set_state(
            self.project_name,
            self.total_seconds,
            self.level,
            self.level_fraction,
            self.running,
            self.session_milestones,
            self.active_session_milestone,
            self.map_objects,
            self.selected_map_object_id,
        )

    def update_canvas_size(self) -> None:
        self.set_content_width(int(self.BASE_WIDTH * self.zoom))
        self.set_content_height(int(self.BASE_HEIGHT * self.zoom))

    def on_click(self, _gesture: Gtk.GestureClick, _n_press: int, x: float, y: float) -> None:
        if self.map_clicked is not None:
            self.map_clicked(x / self.zoom, y / self.zoom)

    def draw(self, _area: Gtk.DrawingArea, cr, _width: int, _height: int) -> None:
        cr.save()
        cr.scale(self.zoom, self.zoom)
        self.draw_sky(cr)
        self.draw_hill(cr)
        self.draw_forest(cr)
        self.draw_path(cr)
        self.draw_landmarks(cr)
        self.draw_map_objects(cr)
        self.draw_milestones(cr)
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
    def route_end_x(self) -> float:
        return self.BASE_WIDTH - self.ROUTE_END_MARGIN

    def route_length(self) -> float:
        return self.route_end_x() - self.ROUTE_START_X

    def fraction_for_scene_x(self, x: float) -> float:
        return min(0.98, max(0.02, (x - self.ROUTE_START_X) / self.route_length()))

    def x_for_fraction(self, fraction: float) -> float:
        return self.ROUTE_START_X + self.route_length() * min(0.98, max(0.02, fraction))

    def map_object_anchor(self, obj: MapObject) -> tuple[float, float]:
        x = self.x_for_fraction(obj.route_fraction)
        return x, self.hill_y(x)

    def map_object_bounds(self, obj: MapObject) -> tuple[float, float, float, float]:
        x, y = self.map_object_anchor(obj)
        if obj.kind == "tree":
            return x - 42, y - 112, 84, 116
        if obj.kind == "house":
            return x - 46, y - 72, 92, 76
        label_width = min(170, max(66, len(obj.label or "Milestone") * 7 + 24))
        return x - label_width / 2 - 8, y - 104, label_width + 16, 108

    def hit_test_map_object(self, scene_x: float, scene_y: float) -> Optional[int]:
        for obj in reversed(self.map_objects):
            x, y, width, height = self.map_object_bounds(obj)
            if x <= scene_x <= x + width and y <= scene_y <= y + height:
                return obj.id
        return None

    def hill_y(self, x: float) -> int:
        terrain = self.terrain
        progress = min(1.0, max(0.0, x / self.route_end_x()))
        phase_a = terrain.seed % 157
        phase_b = (terrain.seed >> 8) % 211
        rise = terrain.rise * (progress ** terrain.curve)
        wave = terrain.wave_a * math.sin((x + phase_a) / 70)
        wave += terrain.wave_b * math.sin((x + phase_b) / 34)
        wave += terrain.difficulty_rank * 2.1 * math.sin((x + phase_a + phase_b) / 19)
        y = 330 - rise + wave
        return max(64, round(y / self.BLOCK) * self.BLOCK)

    def draw_sky(self, cr) -> None:
        terrain = self.terrain
        # Blocky vertical sky bands.
        self.rect(cr, 0, 0, self.BASE_WIDTH, self.BASE_HEIGHT, terrain.sky_low)
        for y, color in [
            (0, terrain.sky_top),
            (48, terrain.sky_top),
            (96, terrain.sky_mid),
            (144, terrain.sky_low),
        ]:
            self.rect(cr, 0, y, self.BASE_WIDTH, 48, color)

        # Square sun.
        sun_x = 520 + (terrain.seed % 7) * 18
        sun_y = 24 + ((terrain.seed >> 5) % 3) * 10
        self.rect(cr, sun_x, sun_y, 56, 56, terrain.sun)
        self.rect(cr, sun_x + 16, sun_y + 16, 24, 24, lighten(terrain.sun, 0.14))

        # Square clouds.
        cloud_positions = [
            (80, 46),
            (320, 34),
            (520, 78),
            (820, 44),
            (1110, 76),
            (1430, 36),
            (1740, 82),
            (2060, 48),
            (2320, 76),
        ]
        for i, (x, y) in enumerate(cloud_positions):
            jitter = ((terrain.seed >> (i * 7)) % 26) - 13
            self.rect(cr, x + jitter, y, 48, 18, terrain.cloud)
            self.rect(cr, x + 20 + jitter, y - 12, 48, 18, lighten(terrain.cloud, 0.07))
            self.rect(cr, x + 54 + jitter, y, 38, 18, darken(terrain.cloud, 0.04))

    def draw_hill(self, cr) -> None:
        block = self.BLOCK
        terrain = self.terrain
        for x in range(-block, self.BASE_WIDTH + block, block):
            top = self.hill_y(x)
            for y in range(top, self.BASE_HEIGHT + block, block):
                # Top grass block, dirt underneath, stone near bottom.
                if y == top:
                    color = terrain.surface
                    self.rect(cr, x, y, block, block, color)
                    self.rect(cr, x, y, block, 4, terrain.surface_highlight)
                elif y < top + 58:
                    color = terrain.earth_a if ((x // block + y // block) % 2) else terrain.earth_b
                    self.rect(cr, x, y, block, block, color)
                elif y > self.BASE_HEIGHT - 56:
                    color = terrain.deep_a if ((x // block + y // block) % 2) else terrain.deep_b
                    self.rect(cr, x, y, block, block, color)
                else:
                    color = (
                        darken(terrain.earth_a, 0.05)
                        if ((x // block + y // block) % 2)
                        else darken(terrain.earth_b, 0.05)
                    )
                    self.rect(cr, x, y, block, block, color)

    def draw_tree(self, cr, x: int, size: int = 1) -> None:
        block = self.BLOCK
        terrain = self.terrain
        ground = self.hill_y(x)
        trunk_w = block * size
        trunk_h = block * 3 * size
        trunk_x = x - trunk_w / 2
        trunk_y = ground - trunk_h
        self.rect(cr, trunk_x, trunk_y, trunk_w, trunk_h, terrain.trunk)
        self.rect(cr, trunk_x + trunk_w * 0.45, trunk_y, trunk_w * 0.25, trunk_h, terrain.trunk_highlight)

        leaf = block * size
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
                terrain.foliage_a if i % 2 else terrain.foliage_b,
            )

        if terrain.vegetation == "snow_pine":
            for dx in (-1, 0, 1):
                self.rect(cr, x + dx * leaf - leaf / 2, start_y - 2, leaf, 5, (0.92, 0.97, 1.00))

    def draw_cactus(self, cr, x: int, size: int = 1) -> None:
        block = self.BLOCK
        terrain = self.terrain
        ground = self.hill_y(x)
        w = block * size
        h = block * 4 * size
        base_x = x - w / 2
        top_y = ground - h
        self.rect(cr, base_x, top_y, w, h, terrain.foliage_a)
        self.rect(cr, base_x + w * 0.55, top_y, w * 0.25, h, terrain.foliage_b)
        self.rect(cr, base_x - block, top_y + block, block, block * 2, terrain.foliage_a)
        self.rect(cr, base_x + w, top_y + block * 2, block, block * 2, terrain.foliage_a)

    def draw_crystal_cluster(self, cr, x: int, size: int = 1) -> None:
        block = self.BLOCK
        terrain = self.terrain
        ground = self.hill_y(x)
        for i, height in enumerate((3, 4, 2)):
            crystal_x = x + (i - 1) * block * size
            self.rect(
                cr,
                crystal_x,
                ground - height * block * size,
                block * size,
                height * block * size,
                terrain.foliage_a,
            )
            self.rect(
                cr,
                crystal_x + block * size * 0.45,
                ground - height * block * size,
                block * size * 0.35,
                height * block * size,
                terrain.foliage_b,
            )
            self.rect(
                cr,
                crystal_x,
                ground - (height + 1) * block * size,
                block * size,
                block * size,
                lighten(terrain.foliage_b, 0.12),
            )

    def draw_dead_tree(self, cr, x: int, size: int = 1) -> None:
        block = self.BLOCK
        terrain = self.terrain
        ground = self.hill_y(x)
        trunk_h = block * 4 * size
        trunk_w = block * size
        trunk_x = x - trunk_w / 2
        trunk_y = ground - trunk_h
        self.rect(cr, trunk_x, trunk_y, trunk_w, trunk_h, terrain.trunk)
        self.rect(cr, trunk_x - block, trunk_y + block, block * 2, block, terrain.trunk_highlight)
        self.rect(cr, trunk_x + trunk_w - 2, trunk_y + block * 2, block * 2, block, terrain.trunk_highlight)

    def draw_vegetation(self, cr, x: int, size: int = 1) -> None:
        if self.terrain.vegetation == "cactus":
            self.draw_cactus(cr, x, size)
        elif self.terrain.vegetation == "crystal":
            self.draw_crystal_cluster(cr, x, size)
        elif self.terrain.vegetation == "dead":
            self.draw_dead_tree(cr, x, size)
        else:
            self.draw_tree(cr, x, size)

    def draw_forest(self, cr) -> None:
        terrain = self.terrain
        count = 18 + ((terrain.seed >> 3) % 8)
        spacing = self.route_length() / max(1, count - 1)
        for i in range(count):
            # Keep the route visible by making the nearest trees small and sparse.
            jitter = ((terrain.seed >> (i + 5)) % 37) - 18
            x = round(self.ROUTE_START_X + i * spacing + jitter)
            size = 1 + (1 if terrain.difficulty_rank <= 2 and i % 5 == 0 else 0)
            self.draw_vegetation(cr, x, size)

    def draw_path(self, cr) -> None:
        # Stepped path made of light dirt blocks.
        block = self.BLOCK
        terrain = self.terrain
        start_x = int(self.ROUTE_START_X - block)
        end_x = int(self.route_end_x() + block)
        for x in range(start_x, end_x, block):
            y = self.hill_y(x) - 2
            color = terrain.path_a if (x // block) % 2 else terrain.path_b
            self.rect(cr, x, y, block, 6, color)

        # Already-climbed path glow.
        progress_x = self.ROUTE_START_X + self.level_fraction * self.route_length()
        for x in range(start_x, int(progress_x), block):
            y = self.hill_y(x) - 6
            self.rect(cr, x, y, block, 5, terrain.path_glow)

    def draw_landmarks(self, cr) -> None:
        terrain = self.terrain
        block = self.BLOCK
        count = 4 + terrain.difficulty_rank * 2
        spacing = self.route_length() / max(1, count - 1)
        for i in range(count):
            x = self.ROUTE_START_X + 96 + i * spacing
            x += ((terrain.seed >> (i * 6 + 9)) % 49) - 24
            y = self.hill_y(x)
            variant = (terrain.seed >> (i * 4)) % 3
            if variant == 0:
                self.rect(cr, x - block, y - block, block * 2, block, terrain.obstacle_a)
                self.rect(cr, x, y - block * 2, block, block, terrain.obstacle_b)
            elif variant == 1:
                self.rect(cr, x - block / 2, y - block * 3, block, block * 3, terrain.obstacle_a)
                self.rect(cr, x - block, y - block * 4, block * 2, block, terrain.obstacle_b)
            else:
                self.rect(cr, x - block, y - block * 2, block, block * 2, terrain.obstacle_a)
                self.rect(cr, x, y - block * 3, block, block * 3, terrain.obstacle_b)
                self.rect(cr, x + block, y - block, block, block, lighten(terrain.obstacle_b, 0.10))

    def draw_house(self, cr, x: float) -> None:
        terrain = self.terrain
        block = self.BLOCK
        y = self.hill_y(x)
        wall = lighten(terrain.earth_a, 0.10)
        roof = terrain.obstacle_b
        shadow = darken(terrain.earth_b, 0.08)
        self.rect(cr, x - block * 2, y - block * 3, block * 4, block * 3, wall)
        self.rect(cr, x - block * 2.5, y - block * 4, block * 5, block, roof)
        self.rect(cr, x - block * 1.5, y - block * 5, block * 3, block, roof)
        self.rect(cr, x - block / 2, y - block * 2, block, block * 2, terrain.trunk)
        self.rect(cr, x + block, y - block * 2.4, block, block, terrain.sky_mid)
        self.rect(cr, x - block * 1.6, y - 3, block * 3.2, 5, shadow)

    def draw_map_object_label(self, cr, obj: MapObject, x: float, y: float) -> None:
        if not obj.label:
            return
        terrain = self.terrain
        label = obj.label if len(obj.label) <= 18 else obj.label[:15] + "..."
        sign_width = min(170, max(58, len(label) * 7 + 24))
        sign_y = max(10, y - 112)
        self.rect(cr, x - sign_width / 2, sign_y, sign_width, 24, lighten(terrain.path_glow, 0.05))
        self.outline_rect(cr, x - sign_width / 2, sign_y, sign_width, 24, darken(terrain.trunk, 0.10))
        self.text(cr, label, x - sign_width / 2 + 10, sign_y + 17, 10, (0.12, 0.09, 0.04))

    def draw_map_objects(self, cr) -> None:
        terrain = self.terrain
        for obj in self.map_objects:
            x, y = self.map_object_anchor(obj)
            if obj.kind == "tree":
                self.draw_tree(cr, round(x), 1)
            elif obj.kind == "house":
                self.draw_house(cr, x)
            else:
                label = obj.label if obj.label else "Milestone"
                sign_width = min(170, max(66, len(label) * 7 + 24))
                self.rect(cr, x - 5, y - 58, 10, 58, terrain.trunk)
                self.rect(cr, x - sign_width / 2, y - 82, sign_width, 26, terrain.path_glow)
                self.outline_rect(cr, x - sign_width / 2, y - 82, sign_width, 26, darken(terrain.trunk, 0.10))
                self.text(cr, label[:18], x - sign_width / 2 + 10, y - 64, 10, (0.12, 0.09, 0.04))
            if obj.kind in {"tree", "house"}:
                self.draw_map_object_label(cr, obj, x, y)
            if obj.id == self.selected_map_object_id:
                bx, by, bw, bh = self.map_object_bounds(obj)
                self.outline_rect(cr, bx, by, bw, bh, (0.08, 0.32, 0.78))

    def draw_milestones(self, cr) -> None:
        terrain = self.terrain
        for i, fraction in enumerate((0.25, 0.50, 0.75), start=1):
            x = self.ROUTE_START_X + self.route_length() * fraction
            y = self.hill_y(x)
            self.rect(cr, x - 4, y - 46, 8, 46, terrain.trunk)
            self.rect(cr, x - 18, y - 58, 36, 18, terrain.path_glow)
            self.text(cr, f"{i * 25}%", x - 14, y - 44, 9, (0.12, 0.09, 0.04))

        total = max(1, self.total_seconds)
        if self.active_session_milestone is not None:
            total = max(total, self.active_session_milestone.total_seconds)
        for index, milestone in enumerate(self.session_milestones):
            fraction = min(0.98, max(0.03, milestone.total_seconds / total))
            x = self.ROUTE_START_X + self.route_length() * fraction
            y = self.hill_y(x)
            label = milestone.name if len(milestone.name) <= 18 else milestone.name[:15] + "..."
            sign_width = min(154, max(52, len(label) * 7 + 20))
            sign_y = max(8, y - (86 if index % 2 == 0 else 112))
            self.rect(cr, x - 5, y - 52, 10, 52, terrain.trunk)
            self.rect(cr, x - sign_width / 2, sign_y, sign_width, 24, terrain.path_glow)
            self.outline_rect(cr, x - sign_width / 2, sign_y, sign_width, 24, darken(terrain.trunk, 0.08))
            self.text(cr, label, x - sign_width / 2 + 9, sign_y + 17, 10, (0.12, 0.09, 0.04))

        if self.active_session_milestone is not None:
            milestone = self.active_session_milestone
            fraction = min(0.98, max(0.03, milestone.total_seconds / total))
            x = self.ROUTE_START_X + self.route_length() * fraction
            y = self.hill_y(x)
            label = milestone.name if len(milestone.name) <= 18 else milestone.name[:15] + "..."
            sign_width = min(174, max(76, len(label) * 7 + 42))
            sign_y = max(8, y - 138)
            self.rect(cr, x - 6, y - 68, 12, 68, terrain.trunk)
            self.rect(cr, x - sign_width / 2, sign_y, sign_width, 28, lighten(terrain.path_glow, 0.08))
            self.outline_rect(cr, x - sign_width / 2, sign_y, sign_width, 28, darken(terrain.trunk, 0.08))
            self.text(cr, "GOAL", x - sign_width / 2 + 9, sign_y + 11, 8, (0.12, 0.09, 0.04))
            self.text(cr, label, x - sign_width / 2 + 38, sign_y + 19, 10, (0.12, 0.09, 0.04))

    def draw_goal_gate(self, cr) -> None:
        terrain = self.terrain
        x = self.route_end_x()
        y = self.hill_y(x) - 64
        self.rect(cr, x, y, 12, 64, terrain.trunk)
        self.rect(cr, x + 52, y, 12, 64, terrain.trunk)
        self.rect(cr, x - 4, y, 72, 12, terrain.trunk_highlight)
        self.rect(cr, x + 10, y - 24, 44, 24, terrain.path_glow)
        self.text(cr, "NEXT", x + 12, y - 7, 12, (0.16, 0.11, 0.04))

    def climber_position(self) -> tuple[float, float]:
        x = self.ROUTE_START_X + self.level_fraction * self.route_length()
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
        terrain = self.terrain
        self.rect(cr, 18, 18, 304, 86, (0.08, 0.10, 0.11))
        self.rect(cr, 22, 22, 296, 78, (0.18, 0.24, 0.27))
        project = self.project_name if len(self.project_name) <= 24 else self.project_name[:21] + "..."
        self.text(cr, project, 36, 46, 16, (0.94, 0.98, 1.00))
        self.text(cr, terrain.biome_name, 36, 68, 13, terrain.path_glow)
        self.text(cr, f"Level {self.level} · {terrain.difficulty_name}", 36, 88, 13, (0.94, 0.98, 1.00))

        hours = self.total_seconds / 3600
        self.rect(cr, 344, 22, 240, 28, (0.08, 0.10, 0.11))
        self.rect(cr, 348, 26, 232 * self.level_fraction, 20, terrain.path_glow)
        self.outline_rect(cr, 344, 22, 240, 28, (0.03, 0.04, 0.04))
        self.text(cr, f"{hours:.1f} total hours", 350, 72, 14, (0.08, 0.10, 0.11))

        if self.running:
            self.text(cr, "LIVE QUEST", 628, 34, 14, (0.15, 0.08, 0.05))
            self.rect(cr, 608, 18, 12, 12, (0.94, 0.20, 0.12))


class QuestHoursWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title=APP_NAME)
        self.set_default_size(DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT)

        self.store = Store()
        self.current_project_id: Optional[int] = None
        self.running = False
        self.paused = False
        self.session_start_wall: Optional[datetime] = None
        self.session_start_monotonic: Optional[float] = None
        self.session_accumulated_seconds = 0
        self.timer_id: Optional[int] = None
        self.goal_notified = False
        self.project_filter = self.store.get_setting("project_filter", "active")
        self.restore_unfinished = self.store.get_setting("restore_unfinished", "1") == "1"
        self.default_goal_minutes = int(self.store.get_setting("default_goal_minutes", "50"))
        self.xp_minutes_per_xp = max(1, int(self.store.get_setting("xp_minutes_per_xp", "1")))
        self.difficulty_hours_per_tier = max(1, int(self.store.get_setting("difficulty_hours_per_tier", "5")))
        self.difficulty_levels_per_tier = max(1, int(self.store.get_setting("difficulty_levels_per_tier", "3")))
        self.default_zoom_percent = max(18, int(self.store.get_setting("default_zoom_percent", "100")))
        self.auto_fit_map = self.store.get_setting("auto_fit_map", "0") == "1"
        self.last_auto_fit_width = 0
        self.selected_map_object_id: Optional[int] = None
        self.loading_map_object_editor = False
        self.project_rows: dict[int, Gtk.ListBoxRow] = {}

        self.build_ui()
        self.refresh_all(select_first=True)
        self.restore_pending_session()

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
        paned.set_vexpand(True)
        paned.set_position(280)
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

        filter_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        filter_label = Gtk.Label(label="Show")
        self.project_filter_combo = Gtk.ComboBoxText()
        for key, label in (("active", "Active"), ("finished", "Finished"), ("all", "All")):
            self.project_filter_combo.append(key, label)
        self.project_filter_combo.set_active_id(self.project_filter)
        self.project_filter_combo.connect("changed", self.on_project_filter_changed)
        filter_box.append(filter_label)
        filter_box.append(self.project_filter_combo)
        left.append(filter_box)

        project_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.rename_button = Gtk.Button(label="Rename")
        self.rename_button.set_tooltip_text("Rename selected project")
        self.rename_button.connect("clicked", self.on_rename_project)
        self.finish_button = Gtk.Button(label="Finish")
        self.finish_button.set_tooltip_text("Mark selected project finished")
        self.finish_button.connect("clicked", self.on_toggle_project_finished)
        self.delete_button = Gtk.Button(label="Delete")
        self.delete_button.add_css_class("destructive-action")
        self.delete_button.set_tooltip_text("Delete selected project and its sessions")
        self.delete_button.connect("clicked", self.on_delete_project)
        project_actions.append(self.rename_button)
        project_actions.append(self.finish_button)
        project_actions.append(self.delete_button)
        left.append(project_actions)

        self.db_label = Gtk.Label(label=f"Data: {self.store.db_path}")
        self.db_label.add_css_class("dim-label")
        self.db_label.set_wrap(True)
        self.db_label.set_xalign(0)
        left.append(self.db_label)

        # Right side: active quest and editable map
        right_scroll = Gtk.ScrolledWindow()
        right_scroll.set_vexpand(True)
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

        self.level_progress_label = Gtk.Label(label="0 XP to next level")
        self.level_progress_label.set_xalign(0)
        right.append(self.level_progress_label)
        self.level_progress = Gtk.ProgressBar()
        right.append(self.level_progress)

        world_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        world_card.add_css_class("card")
        world_card.set_hexpand(True)
        world_card.set_vexpand(True)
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
        zoom_fit = Gtk.Button(label="Fit map")
        zoom_fit.set_tooltip_text("Show the whole terrain")
        zoom_fit.connect("clicked", self.on_zoom_fit)
        zoom_in = Gtk.Button(label="+")
        zoom_in.set_tooltip_text("Zoom in")
        zoom_in.connect("clicked", self.on_zoom_in)
        self.map_auto_fit_check = Gtk.CheckButton(label="Auto")
        self.map_auto_fit_check.set_tooltip_text("Keep the map fitted to the available width")
        self.map_auto_fit_check.set_active(self.auto_fit_map)
        self.map_auto_fit_check.connect("toggled", self.on_auto_fit_toggled)
        world_header.append(world_title)
        world_header.append(self.zoom_label)
        world_header.append(zoom_out)
        world_header.append(zoom_reset)
        world_header.append(zoom_fit)
        world_header.append(zoom_in)
        world_header.append(self.map_auto_fit_check)
        world_card.append(world_header)

        map_tools = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        map_tools.set_margin_start(12)
        map_tools.set_margin_end(12)
        tool_label = Gtk.Label(label="Map tool")
        self.map_tool_combo = Gtk.ComboBoxText()
        for key, label in (
            ("select", "Select/edit"),
            ("tree", "Plant tree"),
            ("milestone", "Put milestone"),
            ("house", "Make house"),
        ):
            self.map_tool_combo.append(key, label)
        self.map_tool_combo.set_active_id("select")
        map_tools.append(tool_label)
        map_tools.append(self.map_tool_combo)
        world_card.append(map_tools)

        self.quest_scene = BlockyQuestScene()
        self.quest_scene.set_difficulty_scaling(self.difficulty_hours_per_tier, self.difficulty_levels_per_tier)
        self.quest_scene.set_zoom(self.default_zoom_percent / 100)
        self.quest_scene.map_clicked = self.on_map_clicked
        self.quest_scene_scroller = Gtk.ScrolledWindow()
        self.quest_scene_scroller.set_min_content_height(460)
        self.quest_scene_scroller.set_margin_start(12)
        self.quest_scene_scroller.set_margin_end(12)
        self.quest_scene_scroller.set_margin_bottom(12)
        self.quest_scene_scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self.quest_scene_scroller.set_vexpand(True)
        self.quest_scene_scroller.set_child(self.quest_scene)
        world_card.append(self.quest_scene_scroller)

        self.map_object_editor = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.map_object_editor.set_margin_start(12)
        self.map_object_editor.set_margin_end(12)
        self.map_object_editor.set_margin_bottom(12)
        self.map_object_kind = Gtk.ComboBoxText()
        for key, label in (("tree", "Tree"), ("milestone", "Milestone"), ("house", "House")):
            self.map_object_kind.append(key, label)
        self.map_object_kind.connect("changed", self.on_map_object_editor_changed)
        self.map_object_label = Gtk.Entry()
        self.map_object_label.set_placeholder_text("Object name")
        self.map_object_label.set_hexpand(True)
        self.map_object_label.connect("changed", self.on_map_object_editor_changed)
        self.map_object_position = Gtk.SpinButton.new_with_range(2, 98, 1)
        self.map_object_position.set_tooltip_text("Route position percent")
        self.map_object_position.connect("value-changed", self.on_map_object_editor_changed)
        self.map_object_rename = Gtk.Button(label="Rename")
        self.map_object_rename.set_tooltip_text("Rename selected map object")
        self.map_object_rename.connect("clicked", self.on_rename_map_object)
        self.map_object_delete = Gtk.Button(label="Delete")
        self.map_object_delete.add_css_class("destructive-action")
        self.map_object_delete.connect("clicked", self.on_delete_map_object)
        self.map_object_editor.append(self.map_object_kind)
        self.map_object_editor.append(self.map_object_label)
        self.map_object_editor.append(self.map_object_position)
        self.map_object_editor.append(self.map_object_rename)
        self.map_object_editor.append(self.map_object_delete)
        world_card.append(self.map_object_editor)

        timer_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        timer_card.add_css_class("card")
        timer_card.set_margin_top(4)
        timer_card.set_margin_bottom(4)
        timer_card.set_margin_start(0)
        timer_card.set_margin_end(0)
        timer_card.set_hexpand(True)
        timer_card.set_vexpand(False)
        timer_card.set_size_request(-1, 190)
        right.append(timer_card)

        self.timer_label = Gtk.Label()
        self.timer_label.set_markup('<span font_family="monospace" size="xx-large" weight="bold">00:00:00</span>')
        self.timer_label.set_margin_top(18)
        timer_card.append(self.timer_label)

        goal_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        goal_box.set_halign(Gtk.Align.CENTER)
        goal_label = Gtk.Label(label="Quest goal")
        self.goal_spin = Gtk.SpinButton.new_with_range(5, 240, 5)
        self.goal_spin.set_value(self.default_goal_minutes)
        self.goal_spin.connect("value-changed", self.on_default_goal_changed)
        min_label = Gtk.Label(label="minutes")
        goal_box.append(goal_label)
        goal_box.append(self.goal_spin)
        goal_box.append(min_label)
        timer_card.append(goal_box)

        self.session_progress = Gtk.ProgressBar()
        self.session_progress.set_margin_start(18)
        self.session_progress.set_margin_end(18)
        timer_card.append(self.session_progress)

        self.active_milestone_label = Gtk.Label(label="")
        self.active_milestone_label.set_xalign(0)
        self.active_milestone_label.set_margin_start(18)
        self.active_milestone_label.set_margin_end(18)
        self.active_milestone_label.add_css_class("dim-label")
        self.active_milestone_label.set_visible(False)
        timer_card.append(self.active_milestone_label)

        name_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        name_box.set_margin_start(18)
        name_box.set_margin_end(18)
        name_label = Gtk.Label(label="Session name")
        name_label.set_xalign(0)
        self.session_name_entry = Gtk.Entry()
        self.session_name_entry.set_placeholder_text("Milestone name")
        self.session_name_entry.set_hexpand(True)
        self.session_name_entry.connect("changed", self.on_session_name_changed)
        name_box.append(name_label)
        name_box.append(self.session_name_entry)
        timer_card.append(name_box)

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        controls.set_halign(Gtk.Align.CENTER)
        self.start_button = Gtk.Button(label="Start Quest")
        self.start_button.add_css_class("suggested-action")
        self.start_button.connect("clicked", self.on_start)
        self.pause_button = Gtk.Button(label="Pause")
        self.pause_button.connect("clicked", self.on_pause_resume)
        self.pause_button.set_sensitive(False)
        self.stop_button = Gtk.Button(label="Stop & Save")
        self.stop_button.add_css_class("destructive-action")
        self.stop_button.connect("clicked", self.on_stop)
        self.stop_button.set_sensitive(False)
        controls.append(self.start_button)
        controls.append(self.pause_button)
        controls.append(self.stop_button)
        timer_card.append(controls)

        self.motivation_label = Gtk.Label(label="Pick a quest. Press Start. Make the number go up.")
        self.motivation_label.set_wrap(True)
        self.motivation_label.add_css_class("dim-label")
        timer_card.append(self.motivation_label)

        self.update_zoom_label()
        self.update_map_view_height()
        self.refresh_map_object_editor()
        GLib.timeout_add(400, self.on_auto_fit_tick)

    def make_dialog(self, title: str) -> Gtk.Dialog:
        dialog = Gtk.Dialog(title=title, transient_for=self, modal=True)
        dialog.set_default_size(360, -1)
        return dialog

    def add_dialog_row(self, box: Gtk.Box, label_text: str, widget: Gtk.Widget) -> None:
        label = Gtk.Label(label=label_text)
        label.set_xalign(0)
        box.append(label)
        box.append(widget)

    def on_project_filter_changed(self, combo: Gtk.ComboBoxText) -> None:
        active = combo.get_active_id()
        self.project_filter = active if active in ("active", "finished", "all") else "active"
        self.store.set_setting("project_filter", self.project_filter)
        self.refresh_all(select_first=True)

    def on_default_goal_changed(self, spin: Gtk.SpinButton) -> None:
        self.default_goal_minutes = int(spin.get_value())
        self.store.set_setting("default_goal_minutes", str(self.default_goal_minutes))
        self.update_active_milestone_label()
        if self.running or self.paused:
            self.update_project_details()

    # ---------- Events ----------
    def selected_project(self) -> Optional[Project]:
        if self.current_project_id is None:
            return None
        return self.store.get_project(self.current_project_id)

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

    def on_rename_project(self, *_args) -> None:
        project = self.selected_project()
        if project is None or self.running or self.paused:
            return
        dialog = self.make_dialog("Rename project")
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Rename", Gtk.ResponseType.OK)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)
        entry = Gtk.Entry()
        entry.set_text(project.name)
        self.add_dialog_row(box, "Project name", entry)
        dialog.get_content_area().append(box)

        def on_response(_dialog: Gtk.Dialog, response: int) -> None:
            if response == Gtk.ResponseType.OK:
                name = entry.get_text().strip()
                if name and name != project.name:
                    try:
                        self.store.rename_project(project.id, name)
                        self.motivation_label.set_text(f"Renamed {project.name} to {name}.")
                        self.refresh_all()
                        self.select_project(project.id)
                    except sqlite3.IntegrityError:
                        self.motivation_label.set_text("Another project already has that name.")
                    except Exception as exc:
                        self.motivation_label.set_text(f"Could not rename project: {exc}")
            _dialog.destroy()

        dialog.connect("response", on_response)
        dialog.present()

    def on_toggle_project_finished(self, *_args) -> None:
        project = self.selected_project()
        if project is None or self.running or self.paused:
            return
        finished = project.finished_at is None
        self.store.set_project_finished(project.id, finished)
        self.motivation_label.set_text(
            f"{project.name} marked finished." if finished else f"{project.name} reopened."
        )
        self.refresh_all()
        self.select_project(project.id)

    def on_delete_project(self, *_args) -> None:
        project = self.selected_project()
        if project is None or self.running or self.paused:
            return
        dialog = self.make_dialog("Delete project")
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Delete", Gtk.ResponseType.OK)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)
        warning = Gtk.Label(label=f"Delete {project.name} and {project.session_count} session(s)?")
        warning.set_wrap(True)
        warning.set_xalign(0)
        box.append(warning)
        dialog.get_content_area().append(box)

        def on_response(_dialog: Gtk.Dialog, response: int) -> None:
            if response == Gtk.ResponseType.OK:
                deleted_name = project.name
                self.store.delete_project(project.id)
                self.current_project_id = None
                self.project_entry.set_text("")
                self.motivation_label.set_text(f"Deleted {deleted_name} and its session history.")
                self.refresh_all(select_first=True)
            _dialog.destroy()

        dialog.connect("response", on_response)
        dialog.present()

    def on_project_selected(self, _listbox: Gtk.ListBox, row: Optional[Gtk.ListBoxRow]) -> None:
        if row is None or self.running or self.paused:
            return
        project_id = getattr(row, "project_id", None)
        if isinstance(project_id, int):
            if self.current_project_id != project_id:
                self.selected_map_object_id = None
            self.current_project_id = project_id
            project = self.store.get_project(project_id)
            if project is not None:
                self.project_entry.set_text(project.name)
            self.update_project_details()
            self.refresh_map_object_editor()

    def on_session_name_changed(self, _entry: Gtk.Entry) -> None:
        self.update_active_milestone_label()
        if self.running or self.paused:
            self.update_project_details()

    def active_milestone_name(self) -> str:
        return self.session_name_entry.get_text().strip() or "Current quest"

    def current_active_milestone(self, project: Project) -> Optional[SessionMilestone]:
        if not self.running and not self.paused:
            return None
        elapsed = self.current_session_elapsed()
        goal_seconds = max(0, int(self.goal_spin.get_value()) * 60)
        target_seconds = project.total_seconds + max(goal_seconds, elapsed)
        return SessionMilestone(name=self.active_milestone_name(), total_seconds=target_seconds)

    def update_active_milestone_label(self) -> None:
        if not self.running and not self.paused:
            self.active_milestone_label.set_text("")
            self.active_milestone_label.set_visible(False)
            return

        elapsed = self.current_session_elapsed()
        goal_seconds = max(0, int(self.goal_spin.get_value()) * 60)
        remaining = max(0, goal_seconds - elapsed)
        status = "reached" if remaining == 0 else f"{format_duration_short(remaining)} to go"
        self.active_milestone_label.set_text(f"Milestone: {self.active_milestone_name()} · {status}")
        self.active_milestone_label.set_visible(True)

    def on_start(self, _button: Gtk.Button) -> None:
        if self.running or self.paused:
            return
        if self.current_project_id is None:
            self.motivation_label.set_text("Create or select a project first.")
            return
        project = self.store.get_project(self.current_project_id)
        if project is not None and project.finished_at is not None:
            self.motivation_label.set_text("This project is finished. Reopen it before starting a quest.")
            return

        self.running = True
        self.paused = False
        self.goal_notified = False
        self.session_accumulated_seconds = 0
        self.session_start_wall = datetime.now()
        self.session_start_monotonic = time.monotonic()
        self.store.clear_pending_session()
        self.timer_id = GLib.timeout_add_seconds(1, self.on_tick)
        self.project_list.set_sensitive(False)
        self.project_entry.set_sensitive(False)
        self.start_button.set_sensitive(False)
        self.pause_button.set_sensitive(True)
        self.pause_button.set_label("Pause")
        self.stop_button.set_sensitive(True)
        self.motivation_label.set_text("Quest started. Stay in the dungeon until the timer earns you XP.")
        self.update_active_milestone_label()
        self.on_tick()

    def on_pause_resume(self, _button: Gtk.Button) -> None:
        if self.running:
            self.session_accumulated_seconds = self.current_session_elapsed()
            self.running = False
            self.paused = True
            self.session_start_monotonic = None
            if self.timer_id is not None:
                GLib.source_remove(self.timer_id)
            self.timer_id = None
            self.pause_button.set_label("Resume")
            self.motivation_label.set_text("Quest paused. Resume when you are back on task.")
            self.update_timer(self.session_accumulated_seconds)
            goal_seconds = int(self.goal_spin.get_value()) * 60
            if goal_seconds > 0:
                self.session_progress.set_fraction(min(1.0, self.session_accumulated_seconds / goal_seconds))
            self.update_active_milestone_label()
            return

        if self.paused:
            self.running = True
            self.paused = False
            self.session_start_monotonic = time.monotonic()
            self.timer_id = GLib.timeout_add_seconds(1, self.on_tick)
            self.pause_button.set_label("Pause")
            self.motivation_label.set_text("Quest resumed. Active time is counting again.")
            self.update_active_milestone_label()
            self.on_tick()

    def on_stop(self, _button: Gtk.Button) -> None:
        self.stop_running_session(save=True)

    def on_tick(self) -> bool:
        if not self.running or self.session_start_monotonic is None:
            return False
        elapsed = self.current_session_elapsed()
        self.update_timer(elapsed)
        self.update_session_goal_progress(elapsed)
        self.update_active_milestone_label()
        return True

    def current_session_elapsed(self) -> int:
        elapsed = self.session_accumulated_seconds
        if self.running and self.session_start_monotonic is not None:
            elapsed += int(time.monotonic() - self.session_start_monotonic)
        return max(0, elapsed)

    def update_session_goal_progress(self, elapsed: int) -> None:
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

    def close_request(self, *_args) -> bool:
        if (self.running or self.paused) and self.restore_unfinished:
            self.save_pending_session_state()
            if self.timer_id is not None:
                GLib.source_remove(self.timer_id)
                self.timer_id = None
        else:
            self.stop_running_session(save=True)
        return False

    def stop_running_session(self, save: bool) -> None:
        if not self.running and not self.paused:
            return
        elapsed = self.current_session_elapsed()

        if self.timer_id is not None:
            GLib.source_remove(self.timer_id)
            self.timer_id = None

        if save and elapsed > 0 and self.current_project_id is not None and self.session_start_wall is not None:
            started = self.session_start_wall.isoformat(timespec="seconds")
            ended = datetime.now().isoformat(timespec="seconds")
            self.store.add_session(
                self.current_project_id,
                self.session_name_entry.get_text(),
                started,
                ended,
                elapsed,
            )
            self.motivation_label.set_text(
                f"Saved {format_duration_short(elapsed)}. XP gained: {elapsed // (60 * self.xp_minutes_per_xp)}."
            )
        else:
            self.motivation_label.set_text("Session stopped.")

        self.running = False
        self.paused = False
        self.session_start_wall = None
        self.session_start_monotonic = None
        self.session_accumulated_seconds = 0
        self.store.clear_pending_session()
        self.project_list.set_sensitive(True)
        self.project_entry.set_sensitive(True)
        self.session_name_entry.set_text("")
        self.start_button.set_sensitive(True)
        self.pause_button.set_label("Pause")
        self.pause_button.set_sensitive(False)
        self.stop_button.set_sensitive(False)
        self.update_active_milestone_label()
        self.update_timer(0)
        self.session_progress.set_fraction(0.0)
        self.refresh_all()

    def notify_goal_complete(self) -> None:
        app = self.get_application()
        if app is None:
            return
        notification = Gio.Notification.new("Quest complete")
        notification.set_body("Your planned session is done. Save it or keep going for bonus XP.")
        app.send_notification(None, notification)

    def save_pending_session_state(self) -> None:
        if self.current_project_id is None or self.session_start_wall is None:
            return
        self.store.save_pending_session(
            {
                "project_id": self.current_project_id,
                "started_at": self.session_start_wall.isoformat(timespec="seconds"),
                "session_name": self.session_name_entry.get_text(),
                "elapsed_seconds": self.current_session_elapsed(),
                "goal_minutes": int(self.goal_spin.get_value()),
            }
        )

    def restore_pending_session(self) -> None:
        payload = self.store.load_pending_session()
        if not payload:
            return
        try:
            project_id = int(payload.get("project_id", 0))
        except Exception:
            return
        project = self.store.get_project(project_id)
        if project is None:
            self.store.clear_pending_session()
            return

        self.current_project_id = project_id
        self.select_project(project_id)
        started_at = str(payload.get("started_at", datetime.now().isoformat(timespec="seconds")))
        try:
            self.session_start_wall = datetime.fromisoformat(started_at)
        except Exception:
            self.session_start_wall = datetime.now()
        self.session_accumulated_seconds = max(0, int(payload.get("elapsed_seconds", 0)))
        self.session_start_monotonic = None
        self.running = False
        self.paused = True
        self.goal_notified = False
        self.session_name_entry.set_text(str(payload.get("session_name", "")))
        try:
            self.goal_spin.set_value(int(payload.get("goal_minutes", self.default_goal_minutes)))
        except Exception:
            self.goal_spin.set_value(self.default_goal_minutes)
        self.project_list.set_sensitive(False)
        self.project_entry.set_sensitive(False)
        self.start_button.set_sensitive(False)
        self.pause_button.set_sensitive(True)
        self.pause_button.set_label("Resume")
        self.stop_button.set_sensitive(True)
        self.update_timer(self.session_accumulated_seconds)
        self.update_active_milestone_label()
        self.motivation_label.set_text("Restored unfinished quest. Resume or Stop & Save when ready.")

    def on_zoom_in(self, _button: Gtk.Button) -> None:
        self.set_auto_fit_map(False)
        self.quest_scene.set_zoom(self.quest_scene.zoom * 1.25)
        self.update_zoom_label()
        self.update_map_view_height()

    def on_zoom_out(self, _button: Gtk.Button) -> None:
        self.set_auto_fit_map(False)
        self.quest_scene.set_zoom(self.quest_scene.zoom / 1.25)
        self.update_zoom_label()
        self.update_map_view_height()

    def on_zoom_reset(self, _button: Gtk.Button) -> None:
        self.set_auto_fit_map(False)
        self.quest_scene.set_zoom(1.0)
        self.update_zoom_label()
        self.update_map_view_height()

    def on_zoom_fit(self, _button: Gtk.Button) -> None:
        self.fit_map_to_view()

    def set_auto_fit_map(self, enabled: bool) -> None:
        if self.auto_fit_map == enabled:
            return
        self.auto_fit_map = enabled
        self.store.set_setting("auto_fit_map", "1" if enabled else "0")
        self.map_auto_fit_check.set_active(enabled)

    def on_auto_fit_toggled(self, check: Gtk.CheckButton) -> None:
        self.auto_fit_map = check.get_active()
        self.store.set_setting("auto_fit_map", "1" if self.auto_fit_map else "0")
        if self.auto_fit_map:
            self.fit_map_to_view()

    def on_auto_fit_tick(self) -> bool:
        if self.auto_fit_map:
            width = self.quest_scene_scroller.get_allocated_width()
            if width > 0 and abs(width - self.last_auto_fit_width) > 8:
                self.fit_map_to_view()
        return True

    def fit_map_to_view(self) -> None:
        available_width = max(320, self.quest_scene_scroller.get_allocated_width() - 28)
        self.quest_scene.set_zoom(available_width / self.quest_scene.BASE_WIDTH)
        self.last_auto_fit_width = self.quest_scene_scroller.get_allocated_width()
        self.update_zoom_label()
        self.update_map_view_height()

    def update_zoom_label(self) -> None:
        self.zoom_label.set_text(f"{round(self.quest_scene.zoom * 100)}%")

    def update_map_view_height(self) -> None:
        content_height = int(self.quest_scene.BASE_HEIGHT * self.quest_scene.zoom)
        self.quest_scene_scroller.set_min_content_height(min(720, max(420, content_height + 28)))

    def on_map_clicked(self, scene_x: float, scene_y: float) -> None:
        project = self.selected_project()
        if project is None:
            self.motivation_label.set_text("Create or select a project first.")
            return

        hit_object_id = self.quest_scene.hit_test_map_object(scene_x, scene_y)
        tool = self.map_tool_combo.get_active_id() or "select"
        if hit_object_id is not None:
            self.selected_map_object_id = hit_object_id
            self.map_tool_combo.set_active_id("select")
            self.update_project_details()
            self.refresh_map_object_editor()
            return
        if tool == "select":
            self.selected_map_object_id = None
            self.update_project_details()
            self.refresh_map_object_editor()
            return

        fraction = self.quest_scene.fraction_for_scene_x(scene_x)
        labels = {"tree": "Tree", "milestone": "Milestone", "house": "House"}
        object_id = self.store.add_map_object(project.id, tool, labels.get(tool, "Milestone"), fraction)
        self.selected_map_object_id = object_id
        self.map_tool_combo.set_active_id("select")
        self.update_project_details()
        self.refresh_map_object_editor()
        self.motivation_label.set_text(f"Added {labels.get(tool, 'map object').lower()} to the route.")

    def selected_map_object(self) -> Optional[MapObject]:
        if self.selected_map_object_id is None:
            return None
        obj = self.store.get_map_object(self.selected_map_object_id)
        if obj is None or obj.project_id != self.current_project_id:
            self.selected_map_object_id = None
            return None
        return obj

    def refresh_map_object_editor(self) -> None:
        obj = self.selected_map_object()
        self.loading_map_object_editor = True
        try:
            self.map_object_editor.set_sensitive(obj is not None)
            if obj is None:
                self.map_object_kind.set_active_id("milestone")
                self.map_object_label.set_text("")
                self.map_object_position.set_value(50)
                return
            self.map_object_kind.set_active_id(obj.kind)
            self.map_object_label.set_text(obj.label)
            self.map_object_position.set_value(round(obj.route_fraction * 100))
        finally:
            self.loading_map_object_editor = False

    def on_map_object_editor_changed(self, *_args) -> None:
        if self.loading_map_object_editor:
            return
        obj = self.selected_map_object()
        if obj is None:
            return
        kind = self.map_object_kind.get_active_id() or obj.kind
        label = self.map_object_label.get_text()
        fraction = self.map_object_position.get_value() / 100
        self.store.update_map_object(obj.id, kind, label, fraction)
        self.update_project_details()

    def on_rename_map_object(self, _button: Gtk.Button) -> None:
        obj = self.selected_map_object()
        if obj is None:
            return
        dialog = self.make_dialog("Rename map object")
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Rename", Gtk.ResponseType.OK)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)
        name = Gtk.Entry()
        name.set_text(obj.label)
        name.set_placeholder_text("Object name")
        self.add_dialog_row(box, "Name", name)
        dialog.get_content_area().append(box)

        def on_response(_dialog: Gtk.Dialog, response: int) -> None:
            if response == Gtk.ResponseType.OK:
                self.store.update_map_object(obj.id, obj.kind, name.get_text(), obj.route_fraction)
                self.motivation_label.set_text("Map object renamed.")
                self.update_project_details()
                self.refresh_map_object_editor()
            _dialog.destroy()

        dialog.connect("response", on_response)
        dialog.present()

    def on_delete_map_object(self, _button: Gtk.Button) -> None:
        obj = self.selected_map_object()
        if obj is None:
            return
        self.store.delete_map_object(obj.id)
        self.selected_map_object_id = None
        self.update_project_details()
        self.refresh_map_object_editor()
        self.motivation_label.set_text("Removed map object.")

    # ---------- Refresh ----------
    def refresh_all(self, select_first: bool = False) -> None:
        self.refresh_projects()
        projects = self.store.list_projects(status_filter=self.project_filter)
        project_ids = {project.id for project in projects}
        if self.current_project_id not in project_ids:
            self.current_project_id = None
        if select_first and self.current_project_id is None and projects:
            self.current_project_id = projects[0].id
        if self.current_project_id is not None:
            self.select_project(self.current_project_id)
        self.update_project_details()
        self.update_project_action_state()
        self.refresh_map_object_editor()

    def refresh_projects(self) -> None:
        while child := self.project_list.get_first_child():
            self.project_list.remove(child)
        self.project_rows.clear()

        for project in self.store.list_projects(status_filter=self.project_filter):
            row = Gtk.ListBoxRow()
            row.project_id = project.id  # type: ignore[attr-defined]
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            box.set_margin_top(10)
            box.set_margin_bottom(10)
            box.set_margin_start(12)
            box.set_margin_end(12)
            text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            text_box.set_hexpand(True)
            name = Gtk.Label(label=project.name)
            name.set_xalign(0)
            if project.finished_at is not None:
                name.add_css_class("dim-label")
            meta_text = "Finished" if project.finished_at is not None else f"{project.session_count} session{'s' if project.session_count != 1 else ''}"
            meta = Gtk.Label(label=meta_text)
            meta.set_xalign(0)
            meta.add_css_class("dim-label")
            total = Gtk.Label(label=format_duration_short(project.total_seconds))
            total.add_css_class("dim-label")
            text_box.append(name)
            text_box.append(meta)
            box.append(text_box)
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
            self.clear_project_details()
            return
        project = self.store.get_project(self.current_project_id)
        if project is None:
            self.clear_project_details()
            return

        self.project_title.set_text(f"{project.name} (Finished)" if project.finished_at else project.name)
        total_seconds = project.total_seconds
        if self.running or self.paused:
            total_seconds += self.current_session_elapsed()

        xp = total_seconds // (60 * self.xp_minutes_per_xp)
        level, previous_xp, next_xp = level_from_xp(xp)
        span = max(1, next_xp - previous_xp)
        level_fraction = min(1.0, max(0.0, (xp - previous_xp) / span))
        self.level_progress.set_fraction(level_fraction)
        self.level_progress_label.set_text(f"{max(0, next_xp - xp)} XP to level {level + 1}")
        self.quest_scene.set_state(
            project.name,
            total_seconds,
            level,
            level_fraction,
            self.running,
            self.store.session_milestones(project.id),
            self.current_active_milestone(project),
            self.store.map_objects(project.id),
            self.selected_map_object_id,
        )

        self.update_project_action_state()

    def clear_project_details(self) -> None:
        self.project_title.set_text("Choose a project")
        self.level_progress.set_fraction(0.0)
        self.level_progress_label.set_text("0 XP to next level")
        self.selected_map_object_id = None
        self.quest_scene.set_state("Choose a project", 0, 1, 0.0, False, [], None, [], None)
        self.update_project_action_state()

    def update_project_action_state(self) -> None:
        project = self.selected_project()
        can_edit = project is not None and not self.running and not self.paused
        self.rename_button.set_sensitive(can_edit)
        self.finish_button.set_sensitive(can_edit)
        self.delete_button.set_sensitive(can_edit)
        self.finish_button.set_label("Reopen" if project is not None and project.finished_at is not None else "Finish")
        can_start = project is not None and project.finished_at is None and not self.running and not self.paused
        self.start_button.set_sensitive(can_start)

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
def clamp_color(value: float) -> float:
    return min(1.0, max(0.0, value))


def lighten(rgb: RGB, amount: float) -> RGB:
    return (
        clamp_color(rgb[0] + amount),
        clamp_color(rgb[1] + amount),
        clamp_color(rgb[2] + amount),
    )


def darken(rgb: RGB, amount: float) -> RGB:
    return (
        clamp_color(rgb[0] - amount),
        clamp_color(rgb[1] - amount),
        clamp_color(rgb[2] - amount),
    )


def terrain_progress_tiers(
    total_seconds: int,
    level: int,
    hours_per_tier: int = 5,
    levels_per_tier: int = 3,
) -> tuple[int, int]:
    hours = max(0, int(total_seconds)) // 3600
    level = max(1, int(level))
    hour_tier = min(4, hours // max(1, int(hours_per_tier)))
    level_tier = min(4, (level - 1) // max(1, int(levels_per_tier)))
    return hour_tier, level_tier


def terrain_profile_key(
    label: str,
    total_seconds: int,
    level: int,
    hours_per_tier: int = 5,
    levels_per_tier: int = 3,
) -> tuple[str, int, int, int, int]:
    hour_tier, level_tier = terrain_progress_tiers(total_seconds, level, hours_per_tier, levels_per_tier)
    return label.strip().casefold(), hour_tier, level_tier, max(1, int(hours_per_tier)), max(1, int(levels_per_tier))


def terrain_profile_for_label(
    label: str,
    total_seconds: int = 0,
    level: int = 1,
    hours_per_tier: int = 5,
    levels_per_tier: int = 3,
) -> TerrainProfile:
    normalized = label.strip().casefold() or "choose a project"
    seed = int.from_bytes(hashlib.blake2b(normalized.encode("utf-8"), digest_size=8).digest(), "big")
    difficulty_names = ["Gentle", "Steady", "Rugged", "Severe", "Legendary"]
    difficulty_seed = seed ^ (seed >> 11) ^ (len(normalized) * 131)
    hour_tier, level_tier = terrain_progress_tiers(total_seconds, level, hours_per_tier, levels_per_tier)
    base_score = difficulty_seed % 5 + 1
    difficulty_score = min(10, base_score + hour_tier + level_tier)
    difficulty_rank = (difficulty_score + 1) // 2
    difficulty_name = f"{difficulty_names[difficulty_rank - 1]} trail {difficulty_score}/10"
    difficulty_push = difficulty_rank - 1

    themes = [
        (
            "Pine Ridge",
            "pine",
            (0.58, 0.78, 0.96),
            (0.50, 0.75, 0.96),
            (0.45, 0.70, 0.92),
            (1.00, 0.86, 0.22),
            (0.93, 0.97, 1.00),
            (0.25, 0.62, 0.20),
            (0.43, 0.78, 0.23),
            (0.45, 0.27, 0.12),
            (0.53, 0.33, 0.16),
            (0.36, 0.36, 0.35),
            (0.28, 0.28, 0.27),
            (0.72, 0.52, 0.25),
            (0.65, 0.45, 0.22),
            (0.95, 0.74, 0.18),
            (0.34, 0.18, 0.08),
            (0.46, 0.25, 0.11),
            (0.07, 0.36, 0.13),
            (0.11, 0.49, 0.18),
            (0.43, 0.43, 0.42),
            (0.25, 0.25, 0.24),
        ),
        (
            "Frost Pass",
            "snow_pine",
            (0.71, 0.86, 0.98),
            (0.62, 0.80, 0.93),
            (0.55, 0.72, 0.86),
            (1.00, 0.78, 0.34),
            (0.96, 0.99, 1.00),
            (0.78, 0.88, 0.92),
            (0.94, 0.98, 1.00),
            (0.42, 0.46, 0.49),
            (0.50, 0.55, 0.58),
            (0.30, 0.38, 0.43),
            (0.22, 0.30, 0.36),
            (0.62, 0.66, 0.67),
            (0.53, 0.58, 0.61),
            (0.64, 0.88, 1.00),
            (0.30, 0.21, 0.15),
            (0.44, 0.31, 0.22),
            (0.10, 0.31, 0.28),
            (0.15, 0.45, 0.42),
            (0.82, 0.92, 0.96),
            (0.50, 0.66, 0.76),
        ),
        (
            "Red Canyon",
            "cactus",
            (0.75, 0.82, 0.92),
            (0.86, 0.69, 0.54),
            (0.92, 0.58, 0.37),
            (1.00, 0.72, 0.24),
            (0.96, 0.88, 0.76),
            (0.62, 0.30, 0.17),
            (0.82, 0.48, 0.23),
            (0.50, 0.21, 0.11),
            (0.60, 0.27, 0.13),
            (0.37, 0.22, 0.18),
            (0.29, 0.17, 0.14),
            (0.79, 0.55, 0.29),
            (0.68, 0.43, 0.22),
            (1.00, 0.66, 0.20),
            (0.37, 0.20, 0.08),
            (0.50, 0.28, 0.12),
            (0.21, 0.46, 0.25),
            (0.31, 0.60, 0.32),
            (0.52, 0.18, 0.13),
            (0.31, 0.11, 0.09),
        ),
        (
            "Crystal Crags",
            "crystal",
            (0.50, 0.70, 0.89),
            (0.44, 0.64, 0.82),
            (0.36, 0.56, 0.75),
            (0.97, 0.86, 0.42),
            (0.86, 0.93, 0.99),
            (0.30, 0.42, 0.54),
            (0.42, 0.58, 0.68),
            (0.27, 0.31, 0.39),
            (0.34, 0.38, 0.47),
            (0.18, 0.24, 0.31),
            (0.14, 0.19, 0.25),
            (0.50, 0.48, 0.64),
            (0.40, 0.38, 0.54),
            (0.61, 0.95, 0.93),
            (0.28, 0.23, 0.20),
            (0.42, 0.34, 0.28),
            (0.29, 0.77, 0.80),
            (0.47, 0.95, 0.92),
            (0.35, 0.63, 0.76),
            (0.18, 0.35, 0.48),
        ),
        (
            "Ashen Volcano",
            "dead",
            (0.47, 0.49, 0.55),
            (0.42, 0.43, 0.47),
            (0.34, 0.35, 0.38),
            (0.96, 0.39, 0.13),
            (0.70, 0.70, 0.72),
            (0.18, 0.18, 0.18),
            (0.31, 0.30, 0.28),
            (0.21, 0.16, 0.14),
            (0.30, 0.22, 0.18),
            (0.12, 0.12, 0.12),
            (0.08, 0.08, 0.08),
            (0.44, 0.19, 0.13),
            (0.35, 0.14, 0.10),
            (1.00, 0.35, 0.11),
            (0.24, 0.14, 0.10),
            (0.34, 0.20, 0.14),
            (0.48, 0.45, 0.38),
            (0.62, 0.56, 0.43),
            (0.77, 0.20, 0.08),
            (0.36, 0.08, 0.05),
        ),
    ]

    theme = themes[(seed >> 5) % len(themes)]
    (
        biome_name,
        vegetation,
        sky_top,
        sky_mid,
        sky_low,
        sun,
        cloud,
        surface,
        surface_highlight,
        earth_a,
        earth_b,
        deep_a,
        deep_b,
        path_a,
        path_b,
        path_glow,
        trunk,
        trunk_highlight,
        foliage_a,
        foliage_b,
        obstacle_a,
        obstacle_b,
    ) = theme

    rise = 188 + difficulty_push * 18 + ((seed >> 12) % 24)
    curve = 0.78 + difficulty_push * 0.04 + ((seed >> 16) % 8) / 100
    wave_a = 7 + difficulty_push * 2 + ((seed >> 20) % 5)
    wave_b = 4 + difficulty_push + ((seed >> 24) % 4)

    return TerrainProfile(
        biome_name=biome_name,
        vegetation=vegetation,
        difficulty_name=difficulty_name,
        difficulty_rank=difficulty_rank,
        seed=seed,
        rise=rise,
        curve=curve,
        wave_a=wave_a,
        wave_b=wave_b,
        sky_top=sky_top,
        sky_mid=sky_mid,
        sky_low=sky_low,
        sun=sun,
        cloud=cloud,
        surface=surface,
        surface_highlight=surface_highlight,
        earth_a=earth_a,
        earth_b=earth_b,
        deep_a=deep_a,
        deep_b=deep_b,
        path_a=path_a,
        path_b=path_b,
        path_glow=path_glow,
        trunk=trunk,
        trunk_highlight=trunk_highlight,
        foliage_a=foliage_a,
        foliage_b=foliage_b,
        obstacle_a=obstacle_a,
        obstacle_b=obstacle_b,
    )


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
