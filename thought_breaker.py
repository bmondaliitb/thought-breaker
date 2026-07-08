#!/usr/bin/env python3
"""
Thought Breaker - a sticky-note thought mapping app.

Run:
    python3 thought_breaker.py

Dependencies on Fedora:
    sudo dnf install python3-gobject gtk4 libadwaita

Dependencies on Ubuntu/Debian:
    sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
"""

from __future__ import annotations

import math
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402


APP_ID = "io.github.example.ThoughtBreaker"
APP_NAME = "Thought Breaker"
APP_SLUG = "thought-breaker"
LEGACY_APP_SLUG = "quest-graph"
DEFAULT_WINDOW_WIDTH = 1180
DEFAULT_WINDOW_HEIGHT = 760


Color = tuple[float, float, float]
STATUS_LABELS = {
    "todo": "Todo",
    "doing": "Doing",
    "done": "Done",
    "blocked": "Blocked",
}
STATUS_COLORS: dict[str, tuple[Color, Color, Color]] = {
    "todo": ((1.00, 0.96, 0.70), (0.78, 0.61, 0.18), (0.18, 0.14, 0.04)),
    "doing": ((0.78, 0.91, 1.00), (0.18, 0.51, 0.78), (0.06, 0.20, 0.31)),
    "done": ((0.78, 0.93, 0.82), (0.20, 0.57, 0.30), (0.04, 0.22, 0.10)),
    "blocked": ((1.00, 0.84, 0.78), (0.78, 0.28, 0.18), (0.34, 0.10, 0.06)),
}


@dataclass(frozen=True)
class Graph:
    id: int
    title: str


@dataclass(frozen=True)
class Node:
    id: int
    graph_id: int
    title: str
    detail: str
    status: str
    x: float
    y: float
    is_goal: bool


@dataclass(frozen=True)
class Edge:
    id: int
    graph_id: int
    from_node_id: int
    to_node_id: int


class GraphStore:
    def __init__(self) -> None:
        data_home = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
        self.app_dir = data_home / APP_SLUG
        self.graph_dir = self.app_dir / "graphs"
        self.state_path = self.app_dir / "state.json"
        self.legacy_graph_dir = data_home / LEGACY_APP_SLUG / "graphs"
        self.migrate_legacy_graphs()
        self.graph_dir.mkdir(parents=True, exist_ok=True)
        self.setup()

    def migrate_legacy_graphs(self) -> None:
        if self.graph_dir.exists() and any(self.graph_dir.glob("graph-*.md")):
            return
        if not self.legacy_graph_dir.exists():
            return
        self.graph_dir.mkdir(parents=True, exist_ok=True)
        for legacy_path in sorted(self.legacy_graph_dir.glob("graph-*.md")):
            graph_id = self.graph_id_for_path(legacy_path)
            if graph_id is None:
                continue
            title, _nodes, _edges = self.parse_graph(legacy_path, graph_id, persist_missing_ids=False)
            target_path = self.path_for_graph_title(graph_id, title)
            if target_path.exists():
                continue
            shutil.copy2(legacy_path, target_path)

    def setup(self) -> None:
        if not self.list_graphs():
            self.seed_graph()
            return
        self.normalize_graph_filenames()

    def seed_graph(self) -> int:
        graph_id = self.next_graph_id()
        nodes = [
            Node(graph_id=graph_id, id=1, title="Main thought", detail="Put the center idea here.", status="todo", x=740, y=260, is_goal=True),
            Node(graph_id=graph_id, id=2, title="Ingredient", detail="A small piece that belongs in this thought.", status="todo", x=470, y=170, is_goal=False),
            Node(graph_id=graph_id, id=3, title="Question", detail="Something still unclear.", status="todo", x=470, y=310, is_goal=False),
        ]
        edges = [
            Edge(id=1, graph_id=graph_id, from_node_id=2, to_node_id=1),
            Edge(id=2, graph_id=graph_id, from_node_id=3, to_node_id=1),
        ]
        self.write_graph(graph_id, "Thought Map", nodes, edges)
        return graph_id

    def list_graphs(self) -> list[Graph]:
        graphs: list[Graph] = []
        for path in self.graph_paths():
            graph_id = self.graph_id_for_path(path)
            if graph_id is None:
                continue
            title, _nodes, _edges = self.parse_graph(path, graph_id, persist_missing_ids=False)
            graphs.append(Graph(id=graph_id, title=title))
        return sorted(graphs, key=lambda graph: graph.id)

    def create_graph(self, title: str) -> int:
        title = title.strip() or "New Thought Map"
        graph_id = self.next_graph_id()
        node = Node(id=1, graph_id=graph_id, title=title, detail="Start writing here.", status="todo", x=760, y=260, is_goal=True)
        self.write_graph(graph_id, title, [node], [])
        return graph_id

    def rename_graph(self, graph_id: int, title: str) -> None:
        title = title.strip() or "Untitled Map"
        _old_title, nodes, edges = self.read_graph(graph_id)
        self.write_graph(graph_id, title, nodes, edges)

    def nodes(self, graph_id: int) -> list[Node]:
        _title, nodes, _edges = self.read_graph(graph_id)
        return nodes

    def edges(self, graph_id: int) -> list[Edge]:
        _title, _nodes, edges = self.read_graph(graph_id)
        return edges

    def read_last_focus(self) -> tuple[Optional[int], Optional[int]]:
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
        except Exception:
            return None, None
        graph_id = raw.get("graph_id")
        node_id = raw.get("node_id")
        return graph_id if isinstance(graph_id, int) else None, node_id if isinstance(node_id, int) else None

    def write_last_focus(self, graph_id: int, node_id: Optional[int]) -> None:
        self.app_dir.mkdir(parents=True, exist_ok=True)
        state = {"graph_id": graph_id, "node_id": node_id}
        self.state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")

    def add_node(
        self,
        graph_id: int,
        title: str,
        detail: str,
        status: str,
        x: float,
        y: float,
        is_goal: bool = False,
    ) -> int:
        graph_title, nodes, edges = self.read_graph(graph_id)
        node_id = self.next_node_id(nodes)
        nodes.append(
            Node(
                id=node_id,
                graph_id=graph_id,
                title=title.strip() or "New bubble",
                detail=detail.strip(),
                status=normalize_status(status),
                x=float(x),
                y=float(y),
                is_goal=is_goal,
            )
        )
        self.write_graph(graph_id, graph_title, nodes, edges)
        return node_id

    def update_node(self, node_id: int, title: str, detail: str, status: str, graph_id: Optional[int] = None) -> None:
        graph_id = graph_id if graph_id is not None else self.graph_id_for_node(node_id)
        if graph_id is None:
            return
        graph_title, nodes, edges = self.read_graph(graph_id)
        nodes = [
            Node(
                id=node.id,
                graph_id=node.graph_id,
                title=title.strip() or "New bubble",
                detail=detail.strip(),
                status=normalize_status(status),
                x=node.x,
                y=node.y,
                is_goal=node.is_goal,
            )
            if node.id == node_id
            else node
            for node in nodes
        ]
        self.write_graph(graph_id, graph_title, nodes, edges)

    def move_node(self, node_id: int, x: float, y: float, graph_id: Optional[int] = None) -> None:
        graph_id = graph_id if graph_id is not None else self.graph_id_for_node(node_id)
        if graph_id is None:
            return
        graph_title, nodes, edges = self.read_graph(graph_id)
        nodes = [
            Node(
                id=node.id,
                graph_id=node.graph_id,
                title=node.title,
                detail=node.detail,
                status=node.status,
                x=float(x),
                y=float(y),
                is_goal=node.is_goal,
            )
            if node.id == node_id
            else node
            for node in nodes
        ]
        self.write_graph(graph_id, graph_title, nodes, edges)

    def delete_node(self, node_id: int, graph_id: Optional[int] = None) -> None:
        graph_id = graph_id if graph_id is not None else self.graph_id_for_node(node_id)
        if graph_id is None:
            return
        graph_title, nodes, edges = self.read_graph(graph_id)
        nodes = [node for node in nodes if node.id != node_id or node.is_goal]
        edges = [edge for edge in edges if edge.from_node_id != node_id and edge.to_node_id != node_id]
        self.write_graph(graph_id, graph_title, nodes, edges)

    def delete_edge(self, graph_id: int, from_node_id: int, to_node_id: int) -> None:
        graph_title, nodes, edges = self.read_graph(graph_id)
        edges = [edge for edge in edges if not (edge.from_node_id == from_node_id and edge.to_node_id == to_node_id)]
        self.write_graph(graph_id, graph_title, nodes, edges)

    def add_edge(self, graph_id: int, from_node_id: int, to_node_id: int) -> None:
        if from_node_id == to_node_id:
            return
        graph_title, nodes, edges = self.read_graph(graph_id)
        if from_node_id not in {node.id for node in nodes} or to_node_id not in {node.id for node in nodes}:
            return
        if not any(edge.from_node_id == from_node_id and edge.to_node_id == to_node_id for edge in edges):
            edges.append(Edge(id=len(edges) + 1, graph_id=graph_id, from_node_id=from_node_id, to_node_id=to_node_id))
            self.write_graph(graph_id, graph_title, nodes, edges)

    def read_graph(self, graph_id: int) -> tuple[str, list[Node], list[Edge]]:
        path = self.path_for_graph(graph_id)
        title, nodes, edges = self.parse_graph(path, graph_id, persist_missing_ids=True)
        return title, nodes, edges

    def path_for_graph(self, graph_id: int) -> Path:
        return self.graph_paths_by_id().get(graph_id, self.graph_dir / f"graph-{graph_id}.md")

    def path_for_graph_title(self, graph_id: int, title: str) -> Path:
        return self.graph_dir / f"graph-{graph_id}-{self.slugify_title(title)}.md"

    def slugify_title(self, title: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")
        return slug or "untitled-map"

    def graph_paths(self) -> list[Path]:
        return [path for _graph_id, path in sorted(self.graph_paths_by_id().items())]

    def graph_paths_by_id(self) -> dict[int, Path]:
        selected: dict[int, Path] = {}
        for path in sorted(self.graph_dir.glob("graph-*.md")):
            graph_id = self.graph_id_for_path(path)
            if graph_id is None:
                continue
            current = selected.get(graph_id)
            if current is None or self.path_preference(path) > self.path_preference(current):
                selected[graph_id] = path
        return selected

    def path_preference(self, path: Path) -> tuple[int, float, str]:
        graph_id = self.graph_id_for_path(path)
        has_title = int(graph_id is not None and path.stem != f"graph-{graph_id}")
        try:
            modified = path.stat().st_mtime
        except OSError:
            modified = 0.0
        return has_title, modified, path.name

    def normalize_graph_filenames(self) -> None:
        for graph in self.list_graphs():
            title, nodes, edges = self.read_graph(graph.id)
            self.write_graph(graph.id, title, nodes, edges)

    def next_graph_id(self) -> int:
        ids = [graph.id for graph in self.list_graphs()]
        return max(ids, default=0) + 1

    def next_node_id(self, nodes: list[Node]) -> int:
        return max((node.id for node in nodes), default=0) + 1

    def graph_id_for_path(self, path: Path) -> Optional[int]:
        match = re.fullmatch(r"graph-(\d+)(?:-[a-z0-9-]+)?\.md", path.name)
        return int(match.group(1)) if match else None

    def graph_id_for_node(self, node_id: int) -> Optional[int]:
        for graph in self.list_graphs():
            if any(node.id == node_id for node in self.nodes(graph.id)):
                return graph.id
        return None

    def parse_graph(self, path: Path, graph_id: int, persist_missing_ids: bool) -> tuple[str, list[Node], list[Edge]]:
        if not path.exists():
            return "Missing Graph", [], []
        lines = path.read_text(encoding="utf-8").splitlines()
        title = path.stem
        nodes: list[Node] = []
        edges: list[Edge] = []
        stack: list[tuple[int, int]] = []
        used_ids: set[int] = set()
        next_id = 1
        generated_ids = False
        root_node_ids: list[int] = []
        pending_extra_edges: list[tuple[int, int]] = []

        for line in lines:
            stripped = line.strip()
            if stripped.startswith("# "):
                title = stripped[2:].strip() or title
                continue
            if not stripped or stripped.startswith("<!--"):
                continue
            match = re.match(r"^(\s*)[-*]\s+(?:\[([ xX~!])\]\s+)?(.+?)\s*$", line)
            if not match:
                if stack and stripped:
                    last_id = stack[-1][1]
                    nodes = [
                        self.with_node_detail(node, f"{node.detail}\n{stripped}".strip())
                        if node.id == last_id
                        else node
                        for node in nodes
                    ]
                continue

            indent = len(match.group(1).replace("\t", "    "))
            status = status_from_checkbox(match.group(2))
            raw_title = match.group(3).strip()
            item_title, metadata = self.extract_metadata(raw_title)
            meta_id = self.metadata_int(metadata, "id")
            if meta_id is None:
                meta_id = self.metadata_hash_id(metadata)
            if meta_id is None or meta_id in used_ids:
                while next_id in used_ids:
                    next_id += 1
                node_id = next_id
                generated_ids = True
            else:
                node_id = meta_id
            used_ids.add(node_id)
            next_id = max(next_id, node_id + 1)

            while stack and indent <= stack[-1][0]:
                stack.pop()
            parent_id = stack[-1][1] if stack else None
            if parent_id is None:
                root_node_ids.append(node_id)
            else:
                edges.append(Edge(id=len(edges) + 1, graph_id=graph_id, from_node_id=node_id, to_node_id=parent_id))

            extra_targets = self.metadata_targets(metadata)
            pending_extra_edges.extend((node_id, target_id) for target_id in extra_targets)
            depth = len(stack)
            order = len(nodes)
            node = Node(
                id=node_id,
                graph_id=graph_id,
                title=item_title or "New bubble",
                detail="",
                status=status,
                x=self.metadata_float(metadata, "x", 820 - depth * 260),
                y=self.metadata_float(metadata, "y", 160 + order * 88),
                is_goal="goal" in metadata,
            )
            nodes.append(node)
            stack.append((indent, node_id))

        if nodes and not any(node.is_goal for node in nodes):
            goal_id = root_node_ids[0] if root_node_ids else nodes[0].id
            nodes = [self.with_node_goal(node, node.id == goal_id) for node in nodes]

        known_ids = {node.id for node in nodes}
        for from_id, to_id in pending_extra_edges:
            if from_id in known_ids and to_id in known_ids and from_id != to_id:
                if not any(edge.from_node_id == from_id and edge.to_node_id == to_id for edge in edges):
                    edges.append(Edge(id=len(edges) + 1, graph_id=graph_id, from_node_id=from_id, to_node_id=to_id))

        if generated_ids and persist_missing_ids:
            self.write_graph(graph_id, title, nodes, edges)
        return title, nodes, edges

    def extract_metadata(self, value: str) -> tuple[str, dict[str, str]]:
        metadata: dict[str, str] = {}
        match = re.search(r"\s+\{([^}]*)\}\s*$", value)
        if not match:
            return value.strip(), metadata
        for token in match.group(1).split():
            if token.startswith("#") and token[1:].isdigit():
                metadata["id"] = token[1:]
            elif "=" in token:
                key, raw = token.split("=", 1)
                metadata[key.strip()] = raw.strip()
            else:
                metadata[token.strip()] = "1"
        return value[: match.start()].strip(), metadata

    def metadata_int(self, metadata: dict[str, str], key: str) -> Optional[int]:
        try:
            return int(metadata[key])
        except Exception:
            return None

    def metadata_float(self, metadata: dict[str, str], key: str, fallback: float) -> float:
        try:
            return float(metadata[key])
        except Exception:
            return float(fallback)

    def metadata_hash_id(self, metadata: dict[str, str]) -> Optional[int]:
        raw = metadata.get("id", "")
        return int(raw) if raw.isdigit() else None

    def metadata_targets(self, metadata: dict[str, str]) -> list[int]:
        raw = metadata.get("to", "")
        targets: list[int] = []
        for part in raw.split(","):
            part = part.strip()
            if part.isdigit():
                targets.append(int(part))
        return targets

    def with_node_detail(self, node: Node, detail: str) -> Node:
        return Node(node.id, node.graph_id, node.title, detail, node.status, node.x, node.y, node.is_goal)

    def with_node_goal(self, node: Node, is_goal: bool) -> Node:
        return Node(node.id, node.graph_id, node.title, node.detail, node.status, node.x, node.y, is_goal)

    def write_graph(self, graph_id: int, title: str, nodes: list[Node], edges: list[Edge]) -> None:
        current_path = self.path_for_graph(graph_id)
        path = self.path_for_graph_title(graph_id, title)
        path.parent.mkdir(parents=True, exist_ok=True)
        if current_path.exists() and current_path != path and not path.exists():
            current_path.replace(path)
        node_by_id = {node.id: node for node in nodes}
        primary_parent = self.primary_parent_map(nodes, edges)
        children: dict[Optional[int], list[Node]] = {}
        for node in nodes:
            children.setdefault(primary_parent.get(node.id), []).append(node)
        for child_nodes in children.values():
            child_nodes.sort(key=lambda node: (node.y, node.x, node.id))

        lines = [
            f"# {title.strip() or 'Untitled Map'}",
            "",
            "<!-- Edit this file directly. Nested notes connect to their parent note. -->",
            "<!-- Metadata keeps graph positions and extra links. -->",
            "",
        ]
        visited: set[int] = set()

        def write_node(node: Node, depth: int) -> None:
            if node.id in visited:
                return
            visited.add(node.id)
            indent = "  " * depth
            extra_targets = [
                edge.to_node_id
                for edge in edges
                if edge.from_node_id == node.id and edge.to_node_id != primary_parent.get(node.id)
            ]
            metadata = [f"#{node.id}"]
            if node.is_goal:
                metadata.append("goal")
            metadata.extend([f"x={round(node.x, 1)}", f"y={round(node.y, 1)}"])
            if extra_targets:
                metadata.append("to=" + ",".join(str(target_id) for target_id in extra_targets if target_id in node_by_id))
            lines.append(f"{indent}- [{checkbox_for_status(node.status)}] {node.title} {{{' '.join(metadata)}}}")
            for detail_line in node.detail.splitlines():
                if detail_line.strip():
                    lines.append(f"{indent}  {detail_line.strip()}")
            for child in children.get(node.id, []):
                write_node(child, depth + 1)

        roots = children.get(None, [])
        roots.sort(key=lambda node: (not node.is_goal, node.y, node.x, node.id))
        for root in roots:
            write_node(root, 0)
        for node in sorted(nodes, key=lambda item: item.id):
            if node.id not in visited:
                write_node(node, 0)

        path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")

    def primary_parent_map(self, nodes: list[Node], edges: list[Edge]) -> dict[int, Optional[int]]:
        node_by_id = {node.id: node for node in nodes}
        result: dict[int, Optional[int]] = {node.id: None for node in nodes}
        for node in nodes:
            if node.is_goal:
                continue
            outgoing = [edge.to_node_id for edge in edges if edge.from_node_id == node.id and edge.to_node_id in node_by_id]
            if not outgoing:
                continue
            result[node.id] = outgoing[0]
        return result


class GraphCanvas(Gtk.DrawingArea):
    def __init__(self) -> None:
        super().__init__()
        self.nodes: dict[int, Node] = {}
        self.edges: list[Edge] = []
        self.selected_node_id: Optional[int] = None
        self.selected_edge: Optional[tuple[int, int]] = None
        self.link_source_id: Optional[int] = None
        self.focus_node_id: Optional[int] = None
        self.tool_mode = "select"
        self.zoom = 1.0
        self.offset_x = 90.0
        self.offset_y = 80.0
        self.drag_node_id: Optional[int] = None
        self.drag_start_screen: tuple[float, float] = (0, 0)
        self.drag_start_node: tuple[float, float] = (0, 0)
        self.drag_start_offset: tuple[float, float] = (0, 0)
        self.drag_mode = "pan"
        self.line_drag_source_id: Optional[int] = None
        self.line_drag_target: Optional[tuple[float, float]] = None
        self.on_node_clicked: Optional[Callable[[int], None]] = None
        self.on_blank_clicked: Optional[Callable[[], None]] = None
        self.on_blank_note_requested: Optional[Callable[[float, float], None]] = None
        self.on_edge_requested: Optional[Callable[[int, int], None]] = None
        self.on_edge_clicked: Optional[Callable[[int, int], None]] = None
        self.on_node_moved: Optional[Callable[[int, float, float], None]] = None
        self.on_node_edit_requested: Optional[Callable[[int], None]] = None
        self.on_node_rename_requested: Optional[Callable[[int], None]] = None
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_draw_func(self.draw)

        click = Gtk.GestureClick()
        click.set_button(1)
        click.connect("pressed", self.on_click_pressed)
        self.add_controller(click)

        right_click = Gtk.GestureClick()
        right_click.set_button(3)
        right_click.connect("pressed", self.on_right_click_pressed)
        self.add_controller(right_click)

        drag = Gtk.GestureDrag()
        drag.set_button(1)
        drag.connect("drag-begin", self.on_drag_begin)
        drag.connect("drag-update", self.on_drag_update)
        drag.connect("drag-end", self.on_drag_end)
        self.add_controller(drag)

        scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect("scroll", self.on_scroll)
        self.add_controller(scroll)

    def set_graph(self, nodes: list[Node], edges: list[Edge], selected_node_id: Optional[int]) -> None:
        self.nodes = {node.id: node for node in nodes}
        self.edges = list(edges)
        self.selected_node_id = selected_node_id if selected_node_id in self.nodes else None
        valid_edges = {(edge.from_node_id, edge.to_node_id) for edge in self.edges}
        if self.selected_edge not in valid_edges:
            self.selected_edge = None
        self.queue_draw()

    def set_selected_node(self, node_id: Optional[int]) -> None:
        self.selected_node_id = node_id if node_id in self.nodes else None
        if self.selected_node_id is not None:
            self.selected_edge = None
        self.queue_draw()

    def set_selected_edge(self, edge: Optional[tuple[int, int]]) -> None:
        valid_edges = {(item.from_node_id, item.to_node_id) for item in self.edges}
        self.selected_edge = edge if edge in valid_edges else None
        if self.selected_edge is not None:
            self.selected_node_id = None
        self.queue_draw()

    def set_link_source(self, node_id: Optional[int]) -> None:
        self.link_source_id = node_id if node_id in self.nodes else None
        self.queue_draw()

    def set_focus_node(self, node_id: Optional[int]) -> None:
        self.focus_node_id = node_id if node_id in self.nodes else None
        self.queue_draw()

    def set_tool_mode(self, mode: str) -> None:
        self.tool_mode = mode if mode in {"select", "note", "line"} else "select"
        if self.tool_mode != "line":
            self.line_drag_source_id = None
            self.line_drag_target = None
        self.queue_draw()

    def visible_node_ids(self) -> set[int]:
        if self.focus_node_id is None or self.focus_node_id not in self.nodes:
            return set(self.nodes)
        visible = {self.focus_node_id}
        for edge in self.edges:
            if edge.from_node_id == self.focus_node_id:
                visible.add(edge.to_node_id)
            if edge.to_node_id == self.focus_node_id:
                visible.add(edge.from_node_id)
        for node in self.nodes.values():
            if node.is_goal:
                visible.add(node.id)
        return visible

    def screen_to_world(self, x: float, y: float) -> tuple[float, float]:
        return (x - self.offset_x) / self.zoom, (y - self.offset_y) / self.zoom

    def world_to_screen(self, x: float, y: float) -> tuple[float, float]:
        return x * self.zoom + self.offset_x, y * self.zoom + self.offset_y

    def node_size(self, node: Node) -> tuple[float, float]:
        if node.is_goal:
            return 246, 124
        if "merge" in node.title.casefold():
            return 226, 132
        return 226, 138

    def node_bounds(self, node: Node) -> tuple[float, float, float, float]:
        width, height = self.node_size(node)
        return node.x - width / 2, node.y - height / 2, width, height

    def prerequisite_ids(self, node_id: int) -> list[int]:
        return [edge.from_node_id for edge in self.edges if edge.to_node_id == node_id and edge.from_node_id in self.nodes]

    def dependent_ids(self, node_id: int) -> list[int]:
        return [edge.to_node_id for edge in self.edges if edge.from_node_id == node_id and edge.to_node_id in self.nodes]

    def unmet_prerequisite_ids(self, node_id: int) -> list[int]:
        return [source_id for source_id in self.prerequisite_ids(node_id) if self.nodes[source_id].status != "done"]

    def dependency_label(self, node: Node) -> str:
        unmet_count = len(self.unmet_prerequisite_ids(node.id))
        prerequisite_count = len(self.prerequisite_ids(node.id))
        if node.status == "done":
            return "Done"
        if unmet_count:
            return f"Needs {unmet_count}"
        if prerequisite_count:
            return "Ready"
        if node.is_goal:
            return "Goal"
        if "merge" in node.title.casefold():
            return "Merge"
        return STATUS_LABELS.get(node.status, "Todo")

    def hit_node(self, screen_x: float, screen_y: float) -> Optional[int]:
        world_x, world_y = self.screen_to_world(screen_x, screen_y)
        visible = self.visible_node_ids()
        for node in sorted(self.nodes.values(), key=lambda item: item.is_goal):
            if node.id not in visible:
                continue
            x, y, width, height = self.node_bounds(node)
            if x <= world_x <= x + width and y <= world_y <= y + height:
                return node.id
        return None

    def hit_edge(self, screen_x: float, screen_y: float) -> Optional[tuple[int, int]]:
        world_x, world_y = self.screen_to_world(screen_x, screen_y)
        visible = self.visible_node_ids()
        best: Optional[tuple[float, tuple[int, int]]] = None
        for edge in self.edges:
            if edge.from_node_id not in visible or edge.to_node_id not in visible:
                continue
            source = self.nodes.get(edge.from_node_id)
            target = self.nodes.get(edge.to_node_id)
            if source is None or target is None:
                continue
            distance = self.distance_to_edge_curve(world_x, world_y, source, target)
            if distance <= 14 / self.zoom and (best is None or distance < best[0]):
                best = (distance, (edge.from_node_id, edge.to_node_id))
        return best[1] if best is not None else None

    def distance_to_edge_curve(self, px: float, py: float, source: Node, target: Node) -> float:
        sx, sy = source.x, source.y
        tx, ty = target.x, target.y
        curve = max(80, abs(tx - sx) * 0.36)
        previous = (sx, sy)
        best = float("inf")
        for index in range(1, 25):
            t = index / 24
            x = self.cubic_bezier(sx, sx + curve, tx - curve, tx, t)
            y = self.cubic_bezier(sy, sy, ty, ty, t)
            best = min(best, self.distance_to_segment(px, py, previous[0], previous[1], x, y))
            previous = (x, y)
        return best

    def cubic_bezier(self, p0: float, p1: float, p2: float, p3: float, t: float) -> float:
        inv = 1 - t
        return inv**3 * p0 + 3 * inv**2 * t * p1 + 3 * inv * t**2 * p2 + t**3 * p3

    def distance_to_segment(self, px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
        dx = bx - ax
        dy = by - ay
        length_sq = dx * dx + dy * dy
        if length_sq == 0:
            return math.hypot(px - ax, py - ay)
        t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length_sq))
        closest_x = ax + t * dx
        closest_y = ay + t * dy
        return math.hypot(px - closest_x, py - closest_y)

    def fit_to_nodes(self) -> None:
        if not self.nodes:
            self.zoom = 1.0
            self.offset_x = 90
            self.offset_y = 80
            self.queue_draw()
            return
        visible = self.visible_node_ids()
        bounds = [self.node_bounds(node) for node in self.nodes.values() if node.id in visible]
        if not bounds:
            return
        min_x = min(x for x, _y, _w, _h in bounds)
        min_y = min(y for _x, y, _w, _h in bounds)
        max_x = max(x + w for x, _y, w, _h in bounds)
        max_y = max(y + h for _x, y, _w, h in bounds)
        width = max(1.0, max_x - min_x)
        height = max(1.0, max_y - min_y)
        view_w = max(320, self.get_allocated_width())
        view_h = max(280, self.get_allocated_height())
        self.zoom = min(1.8, max(0.25, min((view_w - 120) / width, (view_h - 120) / height)))
        self.offset_x = (view_w - width * self.zoom) / 2 - min_x * self.zoom
        self.offset_y = (view_h - height * self.zoom) / 2 - min_y * self.zoom
        self.queue_draw()

    def zoom_by(self, factor: float, anchor_x: Optional[float] = None, anchor_y: Optional[float] = None) -> None:
        if anchor_x is None:
            anchor_x = self.get_allocated_width() / 2
        if anchor_y is None:
            anchor_y = self.get_allocated_height() / 2
        world_x, world_y = self.screen_to_world(anchor_x, anchor_y)
        self.zoom = min(2.8, max(0.25, self.zoom * factor))
        self.offset_x = anchor_x - world_x * self.zoom
        self.offset_y = anchor_y - world_y * self.zoom
        self.queue_draw()

    def on_scroll(self, _controller: Gtk.EventControllerScroll, _dx: float, dy: float) -> bool:
        factor = 1.12 if dy < 0 else 1 / 1.12
        self.zoom_by(factor)
        return True

    def on_click_pressed(self, _gesture: Gtk.GestureClick, n_press: int, x: float, y: float) -> None:
        hit = self.hit_node(x, y)
        if hit is not None:
            if self.tool_mode == "line":
                if self.on_node_clicked is not None:
                    self.on_node_clicked(hit)
                return
            if self.on_node_clicked is not None:
                self.on_node_clicked(hit)
            if n_press >= 2 and self.on_node_edit_requested is not None:
                self.on_node_edit_requested(hit)
            return
        if self.tool_mode == "note" and self.on_blank_note_requested is not None:
            world_x, world_y = self.screen_to_world(x, y)
            self.on_blank_note_requested(world_x, world_y)
            return
        edge = self.hit_edge(x, y)
        if edge is not None and self.on_edge_clicked is not None:
            self.on_edge_clicked(edge[0], edge[1])
            return
        if self.on_blank_clicked is not None:
            self.on_blank_clicked()

    def on_right_click_pressed(self, _gesture: Gtk.GestureClick, _n_press: int, x: float, y: float) -> None:
        hit = self.hit_node(x, y)
        if hit is None:
            return
        if self.on_node_rename_requested is not None:
            self.on_node_rename_requested(hit)

    def on_drag_begin(self, _gesture: Gtk.GestureDrag, x: float, y: float) -> None:
        self.drag_start_screen = (x, y)
        hit = self.hit_node(x, y)
        if self.tool_mode == "line":
            self.drag_node_id = None
            self.drag_mode = "line" if hit is not None else "pan"
            self.line_drag_source_id = hit
            self.line_drag_target = self.screen_to_world(x, y) if hit is not None else None
            if hit is not None:
                self.set_link_source(hit)
            else:
                self.drag_start_offset = (self.offset_x, self.offset_y)
            return
        self.drag_node_id = hit
        if hit is not None and hit in self.nodes:
            self.drag_mode = "node"
            node = self.nodes[hit]
            self.drag_start_node = (node.x, node.y)
        else:
            self.drag_mode = "pan"
            self.drag_start_offset = (self.offset_x, self.offset_y)

    def on_drag_update(self, _gesture: Gtk.GestureDrag, dx: float, dy: float) -> None:
        if self.drag_mode == "line" and self.line_drag_source_id in self.nodes:
            x = self.drag_start_screen[0] + dx
            y = self.drag_start_screen[1] + dy
            self.line_drag_target = self.screen_to_world(x, y)
        elif self.drag_mode == "node" and self.drag_node_id in self.nodes:
            node = self.nodes[self.drag_node_id]
            new_x = self.drag_start_node[0] + dx / self.zoom
            new_y = self.drag_start_node[1] + dy / self.zoom
            self.nodes[node.id] = Node(
                id=node.id,
                graph_id=node.graph_id,
                title=node.title,
                detail=node.detail,
                status=node.status,
                x=new_x,
                y=new_y,
                is_goal=node.is_goal,
            )
        else:
            self.offset_x = self.drag_start_offset[0] + dx
            self.offset_y = self.drag_start_offset[1] + dy
        self.queue_draw()

    def on_drag_end(self, _gesture: Gtk.GestureDrag, _dx: float, _dy: float) -> None:
        if self.drag_mode == "line" and self.line_drag_source_id is not None:
            end_x = self.drag_start_screen[0] + _dx
            end_y = self.drag_start_screen[1] + _dy
            target_id = self.hit_node(end_x, end_y)
            if target_id is not None and target_id != self.line_drag_source_id and self.on_edge_requested is not None:
                self.on_edge_requested(self.line_drag_source_id, target_id)
            self.line_drag_source_id = None
            self.line_drag_target = None
        elif self.drag_mode == "node" and self.drag_node_id in self.nodes and self.on_node_moved is not None:
            node = self.nodes[self.drag_node_id]
            self.on_node_moved(node.id, node.x, node.y)
        self.drag_node_id = None
        self.queue_draw()

    def draw(self, _area: Gtk.DrawingArea, cr, width: int, height: int) -> None:
        self.draw_background(cr, width, height)
        cr.save()
        cr.translate(self.offset_x, self.offset_y)
        cr.scale(self.zoom, self.zoom)
        self.draw_grid(cr, width, height)
        visible = self.visible_node_ids()
        for edge in self.edges:
            if edge.from_node_id not in visible or edge.to_node_id not in visible:
                continue
            self.draw_edge(cr, edge)
        self.draw_line_preview(cr)
        for node in sorted(self.nodes.values(), key=lambda item: (item.id == self.selected_node_id, item.is_goal, item.x)):
            if node.id not in visible:
                continue
            self.draw_node(cr, node)
        cr.restore()

    def draw_background(self, cr, width: int, height: int) -> None:
        cr.set_source_rgb(0.965, 0.975, 0.982)
        cr.rectangle(0, 0, width, height)
        cr.fill()

    def draw_grid(self, cr, width: int, height: int) -> None:
        spacing = 80
        world_left, world_top = self.screen_to_world(0, 0)
        world_right, world_bottom = self.screen_to_world(width, height)
        cr.set_source_rgba(0.42, 0.48, 0.55, 0.14)
        cr.set_line_width(1 / self.zoom)
        start_x = math.floor(world_left / spacing) * spacing
        start_y = math.floor(world_top / spacing) * spacing
        x = start_x
        while x < world_right:
            cr.move_to(x, world_top)
            cr.line_to(x, world_bottom)
            x += spacing
        y = start_y
        while y < world_bottom:
            cr.move_to(world_left, y)
            cr.line_to(world_right, y)
            y += spacing
        cr.stroke()

    def draw_edge(self, cr, edge: Edge) -> None:
        source = self.nodes.get(edge.from_node_id)
        target = self.nodes.get(edge.to_node_id)
        if source is None or target is None:
            return
        sx, sy = source.x, source.y
        tx, ty = target.x, target.y
        color = (0.72, 0.47, 0.16)
        alpha = 0.62
        line_width = 3.5
        if source.status == "done":
            color = (0.16, 0.46, 0.24)
            alpha = 0.70
        selected_label: Optional[str] = None
        if target.id == self.selected_node_id:
            selected_label = "done" if source.status == "done" else "needed"
            alpha = 0.96
            line_width = 6
        elif source.id == self.selected_node_id:
            selected_label = "unlocks"
            color = (0.12, 0.36, 0.78)
            alpha = 0.90
            line_width = 5
        if source.id == self.link_source_id or target.id == self.link_source_id:
            color = (0.12, 0.36, 0.78)
            alpha = 0.95
            line_width = 5
        if self.selected_edge == (edge.from_node_id, edge.to_node_id):
            color = (0.72, 0.15, 0.12)
            alpha = 1.0
            line_width = 7
        cr.set_source_rgba(*color, alpha)
        cr.set_line_width(line_width / self.zoom)
        curve = max(80, abs(tx - sx) * 0.36)
        cr.move_to(sx, sy)
        cr.curve_to(sx + curve, sy, tx - curve, ty, tx, ty)
        cr.stroke()

        angle = math.atan2(ty - sy, tx - sx)
        arrow_len = 16
        cr.set_source_rgba(*color, 0.90)
        cr.move_to(tx, ty)
        cr.line_to(tx - arrow_len * math.cos(angle - 0.45), ty - arrow_len * math.sin(angle - 0.45))
        cr.line_to(tx - arrow_len * math.cos(angle + 0.45), ty - arrow_len * math.sin(angle + 0.45))
        cr.close_path()
        cr.fill()
        if selected_label is not None:
            self.draw_edge_label(cr, sx, sy, tx, ty, selected_label, color)

    def draw_edge_label(self, cr, sx: float, sy: float, tx: float, ty: float, label: str, color: Color) -> None:
        label_x = (sx + tx) / 2
        label_y = (sy + ty) / 2 - 12
        cr.select_font_face("Sans", 0, 1)
        cr.set_font_size(10)
        extents = cr.text_extents(label)
        pad_x = 7
        pad_y = 4
        width = extents.width + pad_x * 2
        height = extents.height + pad_y * 2
        x = label_x - width / 2
        y = label_y - height / 2
        self.round_rect(cr, x, y, width, height, 8)
        cr.set_source_rgba(1, 1, 1, 0.88)
        cr.fill_preserve()
        cr.set_source_rgba(*color, 0.82)
        cr.set_line_width(1 / self.zoom)
        cr.stroke()
        cr.set_source_rgb(*color)
        cr.move_to(label_x - extents.width / 2, label_y + extents.height / 2)
        cr.show_text(label)

    def draw_line_preview(self, cr) -> None:
        if self.line_drag_source_id is None or self.line_drag_target is None:
            return
        source = self.nodes.get(self.line_drag_source_id)
        if source is None:
            return
        tx, ty = self.line_drag_target
        cr.set_source_rgba(0.12, 0.36, 0.78, 0.72)
        cr.set_line_width(4 / self.zoom)
        cr.set_dash([10 / self.zoom, 8 / self.zoom], 0)
        cr.move_to(source.x, source.y)
        cr.line_to(tx, ty)
        cr.stroke()
        cr.set_dash([], 0)

    def draw_node(self, cr, node: Node) -> None:
        x, y, width, height = self.node_bounds(node)
        fill, stroke, text = STATUS_COLORS.get(node.status, STATUS_COLORS["todo"])
        if node.is_goal:
            fill = (0.98, 0.92, 0.73)
            stroke = (0.70, 0.48, 0.12)
            text = (0.20, 0.13, 0.03)
        unmet_count = len(self.unmet_prerequisite_ids(node.id))
        if unmet_count and node.status not in {"done", "blocked"}:
            fill = ((fill[0] + 0.94) / 2, (fill[1] + 0.94) / 2, (fill[2] + 0.94) / 2)
            stroke = (0.72, 0.47, 0.16)
        if node.id == self.selected_node_id:
            self.round_rect(cr, x - 7, y - 7, width + 14, height + 14, 32)
            cr.set_source_rgba(0.09, 0.32, 0.74, 0.18)
            cr.fill()
        if node.id == self.link_source_id:
            self.round_rect(cr, x - 11, y - 11, width + 22, height + 22, 36)
            cr.set_source_rgba(0.09, 0.32, 0.74, 0.28)
            cr.fill()
        self.draw_dependency_relation_halo(cr, node, x, y, width, height)

        self.round_rect(cr, x, y, width, height, 12)
        cr.set_source_rgb(*fill)
        cr.fill_preserve()
        cr.set_source_rgb(*stroke)
        cr.set_line_width(3 / self.zoom)
        cr.stroke()

        corner = 20
        cr.move_to(x + width - corner, y)
        cr.line_to(x + width, y)
        cr.line_to(x + width, y + corner)
        cr.close_path()
        cr.set_source_rgba(1, 1, 1, 0.34)
        cr.fill_preserve()
        cr.set_source_rgba(*stroke, 0.52)
        cr.set_line_width(1 / self.zoom)
        cr.stroke()

        cr.select_font_face("Sans", 0, 1)
        cr.set_source_rgb(*text)
        cr.set_font_size(15)
        text_x = x + 14
        text_y = y + 25
        for line in self.wrap_text(node.title, 24, 2):
            cr.move_to(text_x, text_y)
            cr.show_text(line)
            text_y += 18
        if node.detail.strip():
            cr.select_font_face("Sans", 0, 0)
            cr.set_font_size(11)
            cr.set_source_rgba(*text, 0.82)
            for line in self.wrap_text(node.detail.replace("\n", " "), 32, 3):
                if text_y > y + height - 24:
                    break
                cr.move_to(text_x, text_y + 2)
                cr.show_text(line)
                text_y += 15

        sub = self.dependency_label(node)
        cr.select_font_face("Sans", 0, 1)
        cr.set_font_size(10)
        sub_extents = cr.text_extents(sub)
        badge_w = sub_extents.width + 14
        badge_h = 20
        badge_x = x + width - badge_w - 10
        badge_y = y + height - badge_h - 8
        self.round_rect(cr, badge_x, badge_y, badge_w, badge_h, 10)
        cr.set_source_rgba(1, 1, 1, 0.58)
        cr.fill_preserve()
        cr.set_source_rgba(*stroke, 0.48)
        cr.stroke()
        cr.set_source_rgb(*text)
        cr.move_to(badge_x + 7, badge_y + 14)
        cr.show_text(sub)

    def wrap_text(self, text: str, limit: int, max_lines: int) -> list[str]:
        words = text.strip().split()
        if not words:
            return []
        lines: list[str] = []
        current = ""
        for word in words:
            candidate = word if not current else f"{current} {word}"
            if len(candidate) <= limit:
                current = candidate
                continue
            if current:
                lines.append(current)
            current = word[:limit]
            if len(lines) >= max_lines:
                break
        if current and len(lines) < max_lines:
            lines.append(current)
        if len(lines) == max_lines and words:
            joined = " ".join(words)
            if len(joined) > sum(len(line) for line in lines) + max(0, len(lines) - 1):
                lines[-1] = lines[-1][: max(0, limit - 3)].rstrip() + "..."
        return lines

    def draw_dependency_relation_halo(self, cr, node: Node, x: float, y: float, width: float, height: float) -> None:
        selected = self.selected_node_id
        if selected is None or node.id == selected:
            return
        is_prerequisite = node.id in self.prerequisite_ids(selected)
        is_dependent = node.id in self.dependent_ids(selected)
        if not is_prerequisite and not is_dependent:
            return
        if is_prerequisite:
            color = (0.16, 0.46, 0.24) if node.status == "done" else (0.72, 0.47, 0.16)
        else:
            color = (0.12, 0.36, 0.78)
        self.round_rect(cr, x - 10, y - 10, width + 20, height + 20, 38)
        cr.set_source_rgba(*color, 0.18)
        cr.fill_preserve()
        cr.set_source_rgba(*color, 0.62)
        cr.set_line_width(3 / self.zoom)
        cr.stroke()

    def round_rect(self, cr, x: float, y: float, width: float, height: float, radius: float) -> None:
        radius = min(radius, width / 2, height / 2)
        cr.new_sub_path()
        cr.arc(x + width - radius, y + radius, radius, -math.pi / 2, 0)
        cr.arc(x + width - radius, y + height - radius, radius, 0, math.pi / 2)
        cr.arc(x + radius, y + height - radius, radius, math.pi / 2, math.pi)
        cr.arc(x + radius, y + radius, radius, math.pi, 3 * math.pi / 2)
        cr.close_path()


class ThoughtBreakerWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title=APP_NAME)
        self.set_default_size(DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT)
        self.store = GraphStore()
        graphs = self.store.list_graphs()
        last_graph_id, last_node_id = self.store.read_last_focus()
        graph_ids = {graph.id for graph in graphs}
        self.current_graph_id = last_graph_id if last_graph_id in graph_ids else graphs[0].id
        self.nodes: list[Node] = []
        self.edges: list[Edge] = []
        self.selected_node_id: Optional[int] = last_node_id if last_graph_id == self.current_graph_id else None
        self.selected_edge: Optional[tuple[int, int]] = None
        self.link_source_id: Optional[int] = None
        self.sidebar_collapsed = False
        self.sidebar_width = 360
        self.loading_graph_list = False
        self.loading_inspector = False
        self.markdown_monitor: Optional[Gio.FileMonitor] = None
        self.markdown_reload_source: Optional[int] = None
        self.markdown_page: Optional[Gtk.Widget] = None
        self.markdown_text: Optional[Gtk.TextView] = None
        self.markdown_buffer: Optional[Gtk.TextBuffer] = None
        self.markdown_path_label: Optional[Gtk.Label] = None
        self.markdown_tab_label: Optional[Gtk.Label] = None
        self.markdown_save_button: Optional[Gtk.Button] = None
        self.markdown_close_button: Optional[Gtk.Button] = None
        self.markdown_graph_id: Optional[int] = None
        self.markdown_dirty = False
        self.loading_markdown_buffer = False
        self.inline_note_popover: Optional[Gtk.Popover] = None
        self.switching_canvas_tool = False
        self.branch_counter = 0
        self.build_ui()
        self.refresh_graphs()
        self.load_graph(self.current_graph_id, fit=True)

    def build_ui(self) -> None:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_content(outer)

        header = Adw.HeaderBar()
        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        title = Gtk.Label(label=APP_NAME)
        title.add_css_class("heading")
        subtitle = Gtk.Label(label="Break thoughts into sticky notes and connect them.")
        subtitle.add_css_class("dim-label")
        title_box.append(title)
        title_box.append(subtitle)
        header.set_title_widget(title_box)
        outer.append(header)

        self.paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self.paned.set_position(self.sidebar_width)
        self.paned.set_vexpand(True)
        outer.append(self.paned)

        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        sidebar.set_margin_top(16)
        sidebar.set_margin_bottom(16)
        sidebar.set_margin_start(16)
        sidebar.set_margin_end(16)
        sidebar.set_size_request(320, -1)
        self.sidebar_scroller = Gtk.ScrolledWindow()
        self.sidebar_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.sidebar_scroller.set_min_content_width(352)
        self.sidebar_scroller.set_child(sidebar)
        self.paned.set_start_child(self.sidebar_scroller)

        self.graph_list = Gtk.ListBox()
        self.graph_list.add_css_class("boxed-list")
        self.graph_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.graph_list.connect("row-selected", self.on_graph_row_selected)
        sidebar.append(self.graph_list)

        main = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        main.set_margin_top(12)
        main.set_margin_bottom(12)
        main.set_margin_start(12)
        main.set_margin_end(16)
        self.paned.set_end_child(main)

        workspace = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        workspace.set_hexpand(True)
        workspace.set_vexpand(True)
        main.append(workspace)

        self.main_notebook = Gtk.Notebook()
        self.main_notebook.set_hexpand(True)
        self.main_notebook.set_vexpand(True)
        workspace.append(self.main_notebook)

        graph_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        graph_page.set_hexpand(True)
        graph_page.set_vexpand(True)

        self.canvas = GraphCanvas()
        self.canvas.on_node_clicked = self.on_canvas_node_clicked
        self.canvas.on_blank_clicked = self.on_canvas_blank_clicked
        self.canvas.on_blank_note_requested = self.on_canvas_note_requested
        self.canvas.on_edge_requested = self.on_canvas_edge_requested
        self.canvas.on_edge_clicked = self.on_canvas_edge_clicked
        self.canvas.on_node_moved = self.on_canvas_node_moved
        self.canvas.on_node_edit_requested = self.open_sticky_note_editor
        self.canvas.on_node_rename_requested = self.open_node_rename_dialog
        self.canvas.add_css_class("view")
        graph_page.append(self.canvas)
        self.main_notebook.append_page(graph_page, Gtk.Label(label="Graph"))

        right_tools = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        right_tools.set_valign(Gtk.Align.START)
        right_tools.set_size_request(42, -1)
        main.append(right_tools)

        self.sidebar_toggle = self.icon_toggle_button("open-menu-symbolic", "Show or hide project list")
        self.sidebar_toggle.connect("toggled", self.on_sidebar_toggled)
        right_tools.append(self.sidebar_toggle)
        right_tools.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        right_tools.append(self.icon_button("document-new-symbolic", "New project", self.on_new_graph))
        right_tools.append(self.icon_button("text-x-generic-symbolic", "Edit Markdown file", self.on_show_markdown_path))
        right_tools.append(self.icon_button("insert-text-symbolic", "Edit selected sticky note", lambda _button: self.open_selected_node_dialog()))
        right_tools.append(self.icon_button("checkbox-checked-symbolic", "Mark selected note done or reopen it", self.on_toggle_done_node))
        right_tools.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        self.sticky_button = self.icon_toggle_button("mail-message-new-symbolic", "Sticky note tool: click blank canvas to add editable notes")
        self.sticky_button.connect("toggled", self.on_sticky_toggled)
        right_tools.append(self.sticky_button)
        right_tools.append(self.icon_button("list-add-symbolic", "Add sticky note at center", self.on_add_free_node))
        self.link_button = self.icon_toggle_button("insert-link-symbolic", "Line tool: click or drag from one note to another")
        self.link_button.connect("toggled", self.on_link_toggled)
        right_tools.append(self.link_button)
        delete_button = self.icon_button("user-trash-symbolic", "Delete selected", self.on_delete_node)
        delete_button.add_css_class("destructive-action")
        right_tools.append(delete_button)
        right_tools.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        right_tools.append(self.icon_button("zoom-in-symbolic", "Zoom in", lambda _button: self.canvas.zoom_by(1.16)))
        right_tools.append(self.icon_button("zoom-out-symbolic", "Zoom out", lambda _button: self.canvas.zoom_by(1 / 1.16)))
        right_tools.append(self.icon_button("zoom-fit-best-symbolic", "Fit graph", lambda _button: self.canvas.fit_to_nodes()))
        right_tools.append(self.icon_button("view-refresh-symbolic", "Reset view", self.on_zoom_reset))

    def icon_button(self, icon_name: str, tooltip: str, callback) -> Gtk.Button:
        button = Gtk.Button()
        button.set_child(Gtk.Image.new_from_icon_name(icon_name))
        button.set_tooltip_text(tooltip)
        button.set_size_request(36, 36)
        button.connect("clicked", callback)
        return button

    def icon_toggle_button(self, icon_name: str, tooltip: str) -> Gtk.ToggleButton:
        button = Gtk.ToggleButton()
        button.set_child(Gtk.Image.new_from_icon_name(icon_name))
        button.set_tooltip_text(tooltip)
        button.set_size_request(36, 36)
        return button

    def refresh_graphs(self) -> None:
        self.loading_graph_list = True
        try:
            while child := self.graph_list.get_first_child():
                self.graph_list.remove(child)
            active_row: Optional[Gtk.ListBoxRow] = None
            for graph in self.store.list_graphs():
                row = Gtk.ListBoxRow()
                row.graph_id = graph.id  # type: ignore[attr-defined]
                label = Gtk.Label(label=graph.title)
                label.set_xalign(0)
                label.set_margin_top(10)
                label.set_margin_bottom(10)
                label.set_margin_start(12)
                label.set_margin_end(12)
                row.set_child(label)
                self.add_graph_row_rename_gesture(row)
                self.graph_list.append(row)
                if graph.id == self.current_graph_id:
                    active_row = row
            if active_row is not None:
                self.graph_list.select_row(active_row)
        finally:
            self.loading_graph_list = False

    def load_graph(self, graph_id: int, fit: bool = False) -> None:
        self.current_graph_id = graph_id
        self.watch_markdown_file(graph_id)
        self.nodes = self.store.nodes(graph_id)
        self.edges = self.store.edges(graph_id)
        valid_edges = {(edge.from_node_id, edge.to_node_id) for edge in self.edges}
        if self.selected_edge not in valid_edges:
            self.selected_edge = None
        ids = {node.id for node in self.nodes}
        if self.selected_node_id not in ids:
            goal = next((node for node in self.nodes if node.is_goal), None)
            self.selected_node_id = goal.id if goal is not None else None
        self.canvas.set_graph(self.nodes, self.edges, self.selected_node_id)
        self.canvas.set_selected_edge(self.selected_edge)
        self.update_focus_view()
        if fit:
            GLib.idle_add(lambda: (self.canvas.fit_to_nodes(), False)[1])
        self.sync_markdown_editor_with_graph(graph_id)
        self.persist_last_focus()

    def node_by_id(self, node_id: Optional[int]) -> Optional[Node]:
        if node_id is None:
            return None
        return next((node for node in self.nodes if node.id == node_id), None)

    def replace_node_locally(self, updated: Node) -> None:
        self.nodes = [updated if node.id == updated.id else node for node in self.nodes]
        self.canvas.set_graph(self.nodes, self.edges, self.selected_node_id)
        self.update_focus_view()

    def update_focus_view(self) -> None:
        if not hasattr(self, "canvas"):
            return
        self.canvas.set_focus_node(None)

    def persist_last_focus(self) -> None:
        self.store.write_last_focus(self.current_graph_id, self.selected_node_id)

    def on_graph_row_selected(self, _listbox: Gtk.ListBox, row: Optional[Gtk.ListBoxRow]) -> None:
        if self.loading_graph_list or row is None:
            return
        graph_id = getattr(row, "graph_id", None)
        if not isinstance(graph_id, int):
            return
        if graph_id != self.current_graph_id:
            self.selected_node_id = None
            self.selected_edge = None
            self.link_source_id = None
            self.link_button.set_active(False)
            self.load_graph(graph_id, fit=True)

    def add_graph_row_rename_gesture(self, row: Gtk.ListBoxRow) -> None:
        right_click = Gtk.GestureClick()
        right_click.set_button(3)

        def on_pressed(_gesture: Gtk.GestureClick, _n_press: int, _x: float, _y: float) -> None:
            graph_id = getattr(row, "graph_id", None)
            if not isinstance(graph_id, int):
                return
            self.graph_list.select_row(row)
            if graph_id != self.current_graph_id:
                self.selected_node_id = None
                self.selected_edge = None
                self.link_source_id = None
                self.link_button.set_active(False)
                self.load_graph(graph_id, fit=True)
            self.open_graph_rename_dialog(graph_id)

        right_click.connect("pressed", on_pressed)
        row.add_controller(right_click)

    def on_new_graph(self, _button: Gtk.Button) -> None:
        graph_id = self.store.create_graph("New Thought Map")
        self.current_graph_id = graph_id
        self.selected_node_id = None
        self.refresh_graphs()
        self.load_graph(graph_id, fit=True)

    def open_graph_rename_dialog(self, graph_id: int) -> None:
        graph = next((item for item in self.store.list_graphs() if item.id == graph_id), None)
        dialog = Gtk.Dialog(title="Rename project", transient_for=self, modal=True)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Rename", Gtk.ResponseType.OK)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)
        entry = Gtk.Entry()
        entry.set_text(graph.title if graph is not None else "")
        box.append(Gtk.Label(label="Project name"))
        box.append(entry)
        dialog.get_content_area().append(box)
        entry.connect("activate", lambda _entry: dialog.response(Gtk.ResponseType.OK))

        def on_response(_dialog: Gtk.Dialog, response: int) -> None:
            if response == Gtk.ResponseType.OK:
                self.store.rename_graph(graph_id, entry.get_text())
                self.refresh_graphs()
                if graph_id == self.current_graph_id:
                    self.load_graph(self.current_graph_id)
            _dialog.destroy()

        dialog.connect("response", on_response)
        dialog.present()
        entry.grab_focus()

    def on_show_markdown_path(self, _button: Gtk.Button) -> None:
        self.open_markdown_editor_tab()

    def open_markdown_editor_tab(self) -> None:
        if self.markdown_page is None:
            self.markdown_page = self.build_markdown_editor()
            self.markdown_tab_label = Gtk.Label(label="Markdown")
            self.main_notebook.append_page(self.markdown_page, self.markdown_tab_label)
        self.markdown_graph_id = self.current_graph_id
        self.load_markdown_editor_from_disk(force=True)
        page_num = self.main_notebook.page_num(self.markdown_page)
        if page_num >= 0:
            self.main_notebook.set_current_page(page_num)

    def build_markdown_editor(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.set_hexpand(True)
        page.set_vexpand(True)

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        controls.set_margin_top(6)
        controls.set_margin_start(6)
        controls.set_margin_end(6)

        self.markdown_save_button = Gtk.Button(label="Save Markdown")
        self.markdown_save_button.connect("clicked", self.on_save_markdown)
        graph_button = Gtk.Button(label="Graph")
        graph_button.connect("clicked", self.on_show_graph_tab)
        self.markdown_close_button = Gtk.Button(label="Close")
        self.markdown_close_button.connect("clicked", self.on_close_markdown_editor)
        self.markdown_path_label = Gtk.Label(label="")
        self.markdown_path_label.set_xalign(0)
        self.markdown_path_label.set_hexpand(True)

        controls.append(self.markdown_save_button)
        controls.append(graph_button)
        controls.append(self.markdown_close_button)
        controls.append(self.markdown_path_label)
        page.append(controls)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.set_hexpand(True)
        scroller.set_vexpand(True)
        self.markdown_text = Gtk.TextView()
        self.markdown_text.set_monospace(True)
        self.markdown_text.set_wrap_mode(Gtk.WrapMode.NONE)
        self.markdown_text.set_left_margin(12)
        self.markdown_text.set_right_margin(12)
        self.markdown_text.set_top_margin(12)
        self.markdown_text.set_bottom_margin(12)
        self.markdown_buffer = self.markdown_text.get_buffer()
        self.markdown_buffer.connect("changed", self.on_markdown_buffer_changed)
        scroller.set_child(self.markdown_text)
        page.append(scroller)

        self.set_markdown_dirty(False)
        return page

    def sync_markdown_editor_with_graph(self, graph_id: int) -> None:
        if self.markdown_page is None or self.markdown_buffer is None:
            return
        if self.markdown_graph_id != graph_id:
            return
        if not self.markdown_dirty:
            self.load_markdown_editor_from_disk(force=True)

    def load_markdown_editor_from_disk(self, force: bool = False) -> None:
        if self.markdown_buffer is None:
            return
        if self.markdown_dirty and not force:
            return
        graph_id = self.markdown_graph_id if self.markdown_graph_id is not None else self.current_graph_id
        path = self.store.path_for_graph(graph_id)
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        self.loading_markdown_buffer = True
        self.markdown_buffer.set_text(text)
        self.loading_markdown_buffer = False
        if self.markdown_path_label is not None:
            self.markdown_path_label.set_text(str(path))
        self.set_markdown_dirty(False)

    def set_markdown_dirty(self, dirty: bool) -> None:
        self.markdown_dirty = dirty
        if self.markdown_save_button is not None:
            self.markdown_save_button.set_sensitive(dirty)
        if self.markdown_tab_label is not None:
            self.markdown_tab_label.set_text("Markdown *" if dirty else "Markdown")

    def on_markdown_buffer_changed(self, _buffer: Gtk.TextBuffer) -> None:
        if self.loading_markdown_buffer:
            return
        self.set_markdown_dirty(True)

    def on_save_markdown(self, _button: Gtk.Button) -> None:
        self.save_markdown_editor()

    def save_markdown_editor(self) -> bool:
        if self.markdown_buffer is None:
            return False
        graph_id = self.markdown_graph_id if self.markdown_graph_id is not None else self.current_graph_id
        path = self.store.path_for_graph(graph_id)
        start, end = self.markdown_buffer.get_bounds()
        path.write_text(self.markdown_buffer.get_text(start, end, True), encoding="utf-8")
        title, nodes, edges = self.store.read_graph(graph_id)
        self.store.write_graph(graph_id, title, nodes, edges)
        self.current_graph_id = graph_id
        self.set_markdown_dirty(False)
        self.refresh_graphs()
        self.load_graph(graph_id, fit=True)
        self.load_markdown_editor_from_disk(force=True)
        return True

    def on_show_graph_tab(self, _button: Gtk.Button) -> None:
        self.main_notebook.set_current_page(0)

    def on_close_markdown_editor(self, _button: Gtk.Button) -> None:
        if self.markdown_dirty:
            dialog = Gtk.Dialog(title="Unsaved Markdown", transient_for=self, modal=True)
            dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
            dialog.add_button("Discard", Gtk.ResponseType.REJECT)
            dialog.add_button("Save", Gtk.ResponseType.OK)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.set_margin_top(12)
            box.set_margin_bottom(12)
            box.set_margin_start(12)
            box.set_margin_end(12)
            box.append(Gtk.Label(label="Save Markdown changes before closing?"))
            dialog.get_content_area().append(box)

            def on_response(_dialog: Gtk.Dialog, response: int) -> None:
                if response == Gtk.ResponseType.OK:
                    if self.save_markdown_editor():
                        self.close_markdown_editor()
                elif response == Gtk.ResponseType.REJECT:
                    self.close_markdown_editor()
                _dialog.destroy()

            dialog.connect("response", on_response)
            dialog.present()
            return
        self.close_markdown_editor()

    def close_markdown_editor(self) -> None:
        if self.markdown_page is None:
            self.main_notebook.set_current_page(0)
            return
        page_num = self.main_notebook.page_num(self.markdown_page)
        self.main_notebook.set_current_page(0)
        if page_num >= 0:
            self.main_notebook.remove_page(page_num)
        self.markdown_page = None
        self.markdown_text = None
        self.markdown_buffer = None
        self.markdown_path_label = None
        self.markdown_tab_label = None
        self.markdown_save_button = None
        self.markdown_close_button = None
        self.markdown_graph_id = None
        self.markdown_dirty = False
        self.loading_markdown_buffer = False

    def watch_markdown_file(self, graph_id: int) -> None:
        if self.markdown_monitor is not None:
            self.markdown_monitor.cancel()
            self.markdown_monitor = None

        path = self.store.path_for_graph(graph_id)
        try:
            self.markdown_monitor = Gio.File.new_for_path(str(path)).monitor_file(Gio.FileMonitorFlags.NONE, None)
        except GLib.Error:
            return
        self.markdown_monitor.connect("changed", self.on_markdown_file_changed)

    def on_markdown_file_changed(
        self,
        _monitor: Gio.FileMonitor,
        _file: Gio.File,
        _other_file: Optional[Gio.File],
        event_type: Gio.FileMonitorEvent,
    ) -> None:
        useful_events = {
            Gio.FileMonitorEvent.CHANGES_DONE_HINT,
            Gio.FileMonitorEvent.CREATED,
            Gio.FileMonitorEvent.DELETED,
        }
        for event_name in ("MOVED", "RENAMED", "MOVED_IN", "MOVED_OUT"):
            event = getattr(Gio.FileMonitorEvent, event_name, None)
            if event is not None:
                useful_events.add(event)
        if event_type not in useful_events:
            return
        if self.markdown_reload_source is not None:
            GLib.source_remove(self.markdown_reload_source)
        self.markdown_reload_source = GLib.timeout_add(200, self.reload_markdown_from_disk)

    def reload_markdown_from_disk(self) -> bool:
        self.markdown_reload_source = None
        current_id = self.current_graph_id
        if not self.store.path_for_graph(current_id).exists():
            graphs = self.store.list_graphs()
            if not graphs:
                current_id = self.store.seed_graph()
            else:
                current_id = graphs[0].id
            self.selected_node_id = None
        self.refresh_graphs()
        self.load_graph(current_id)
        self.sync_markdown_editor_with_graph(current_id)
        return False

    def on_sidebar_toggled(self, button: Gtk.ToggleButton) -> None:
        self.sidebar_collapsed = button.get_active()
        if self.sidebar_collapsed:
            current_width = self.paned.get_position()
            if current_width > 80:
                self.sidebar_width = current_width
            self.sidebar_scroller.set_visible(False)
            self.paned.set_position(0)
            button.set_tooltip_text("Show project list")
            return

        self.sidebar_scroller.set_visible(True)
        self.paned.set_position(max(352, self.sidebar_width))
        button.set_tooltip_text("Hide project list")

    def on_canvas_node_clicked(self, node_id: int) -> None:
        self.selected_edge = None
        if self.link_button.get_active():
            if self.link_source_id is None:
                self.link_source_id = node_id
                self.selected_node_id = node_id
            elif self.link_source_id != node_id:
                self.store.add_edge(self.current_graph_id, self.link_source_id, node_id)
                self.link_source_id = None
                self.load_graph(self.current_graph_id)
            self.canvas.set_link_source(self.link_source_id)
        else:
            self.selected_node_id = node_id
        self.canvas.set_selected_node(self.selected_node_id)
        self.update_focus_view()
        self.persist_last_focus()

    def on_canvas_blank_clicked(self) -> None:
        if self.link_button.get_active():
            self.link_source_id = None
            self.canvas.set_link_source(None)
            return
        self.selected_node_id = None
        self.selected_edge = None
        self.canvas.set_selected_node(None)
        self.canvas.set_selected_edge(None)
        self.update_focus_view()

    def on_canvas_edge_clicked(self, from_node_id: int, to_node_id: int) -> None:
        self.selected_node_id = None
        self.selected_edge = (from_node_id, to_node_id)
        self.canvas.set_selected_node(None)
        self.canvas.set_selected_edge(self.selected_edge)
        self.update_focus_view()

    def on_canvas_note_requested(self, x: float, y: float) -> None:
        node_id = self.store.add_node(self.current_graph_id, "New sticky note", "", "todo", x, y, False)
        self.selected_node_id = node_id
        self.selected_edge = None
        self.load_graph(self.current_graph_id)
        GLib.idle_add(lambda: (self.open_sticky_note_editor(node_id), False)[1])

    def on_canvas_edge_requested(self, from_node_id: int, to_node_id: int) -> None:
        self.store.add_edge(self.current_graph_id, from_node_id, to_node_id)
        self.link_source_id = None
        self.selected_node_id = to_node_id
        self.selected_edge = None
        self.load_graph(self.current_graph_id)
        self.canvas.set_link_source(None)
        self.canvas.set_selected_node(self.selected_node_id)

    def on_canvas_node_moved(self, node_id: int, x: float, y: float) -> None:
        self.store.move_node(node_id, x, y, self.current_graph_id)
        self.load_graph(self.current_graph_id)

    def on_sticky_toggled(self, button: Gtk.ToggleButton) -> None:
        if self.switching_canvas_tool:
            return
        self.switching_canvas_tool = True
        try:
            if button.get_active():
                self.link_button.set_active(False)
                self.link_source_id = None
                self.canvas.set_link_source(None)
                self.canvas.set_tool_mode("note")
            else:
                self.canvas.set_tool_mode("select" if not self.link_button.get_active() else "line")
        finally:
            self.switching_canvas_tool = False

    def on_link_toggled(self, button: Gtk.ToggleButton) -> None:
        if self.switching_canvas_tool:
            return
        self.switching_canvas_tool = True
        try:
            if button.get_active():
                self.sticky_button.set_active(False)
                self.link_source_id = self.selected_node_id
                self.canvas.set_tool_mode("line")
            else:
                self.link_source_id = None
                self.canvas.set_tool_mode("select" if not self.sticky_button.get_active() else "note")
            self.canvas.set_link_source(self.link_source_id)
        finally:
            self.switching_canvas_tool = False

    def sync_canvas_tool_mode(self) -> None:
        if self.link_button.get_active():
            self.canvas.set_tool_mode("line")
        elif self.sticky_button.get_active():
            self.canvas.set_tool_mode("note")
        else:
            self.canvas.set_tool_mode("select")

    def on_add_free_node(self, _button: Gtk.Button) -> None:
        view_x = self.canvas.get_allocated_width() / 2
        view_y = self.canvas.get_allocated_height() / 2
        x, y = self.canvas.screen_to_world(view_x, view_y)
        node_id = self.store.add_node(self.current_graph_id, "New sticky note", "", "todo", x, y, False)
        self.selected_node_id = node_id
        self.load_graph(self.current_graph_id)
        GLib.idle_add(lambda: (self.open_sticky_note_editor(node_id), False)[1])

    def on_delete_node(self, _button: Gtk.Button) -> None:
        if self.selected_edge is not None:
            from_node_id, to_node_id = self.selected_edge
            self.store.delete_edge(self.current_graph_id, from_node_id, to_node_id)
            self.selected_edge = None
            self.load_graph(self.current_graph_id)
            return
        node = self.node_by_id(self.selected_node_id)
        if node is None:
            return
        if node.is_goal:
            return
        self.store.delete_node(node.id, self.current_graph_id)
        self.selected_node_id = None
        self.load_graph(self.current_graph_id)

    def on_toggle_done_node(self, _button: Gtk.Button) -> None:
        node = self.node_by_id(self.selected_node_id)
        if node is None:
            return
        new_status = "todo" if node.status == "done" else "done"
        self.update_note_status(node, new_status)

    def update_note_status(self, node: Node, status: str) -> None:
        self.store.update_node(node.id, node.title, node.detail, status, self.current_graph_id)
        self.selected_node_id = node.id
        self.load_graph(self.current_graph_id)

    def on_zoom_reset(self, _button: Gtk.Button) -> None:
        self.canvas.zoom = 1.0
        self.canvas.offset_x = 90
        self.canvas.offset_y = 80
        self.canvas.queue_draw()

    def open_selected_node_dialog(self) -> None:
        if self.selected_node_id is not None:
            self.open_sticky_note_editor(self.selected_node_id)

    def open_sticky_note_editor(self, node_id: int) -> None:
        node = self.node_by_id(node_id)
        if node is None:
            return
        if self.inline_note_popover is not None:
            self.inline_note_popover.popdown()

        self.selected_node_id = node.id
        self.canvas.set_selected_node(node.id)
        self.update_focus_view()
        self.persist_last_focus()

        popover = Gtk.Popover()
        popover.set_parent(self.canvas)
        popover.set_autohide(True)
        popover.set_has_arrow(False)
        screen_x, screen_y = self.canvas.world_to_screen(node.x, node.y)
        node_width, node_height = self.canvas.node_size(node)
        rect = Gdk.Rectangle()
        rect.x = int(screen_x - node_width * self.canvas.zoom / 2)
        rect.y = int(screen_y - node_height * self.canvas.zoom / 2)
        rect.width = int(node_width * self.canvas.zoom)
        rect.height = int(node_height * self.canvas.zoom)
        popover.set_pointing_to(rect)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(10)
        box.set_margin_bottom(10)
        box.set_margin_start(10)
        box.set_margin_end(10)

        text = Gtk.TextView()
        text.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        text.set_left_margin(8)
        text.set_right_margin(8)
        text.set_top_margin(8)
        text.set_bottom_margin(8)
        text.set_size_request(300, 170)
        initial_text = node.title
        if node.detail.strip():
            initial_text = f"{initial_text}\n{node.detail.strip()}"
        text.get_buffer().set_text(initial_text)

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        status_button = Gtk.Button(label="Reopen" if node.status == "done" else "Mark Done")
        save = Gtk.Button(label="Save")
        save.add_css_class("suggested-action")
        controls.append(status_button)
        controls.append(save)

        box.append(text)
        box.append(controls)
        popover.set_child(box)

        saved = False

        def save_note(status_override: Optional[str] = None) -> None:
            nonlocal saved
            if saved:
                return
            saved = True
            start, end = text.get_buffer().get_bounds()
            raw = text.get_buffer().get_text(start, end, True).strip()
            lines = raw.splitlines()
            title = next((line.strip() for line in lines if line.strip()), "New sticky note")
            first_title_index = next((index for index, line in enumerate(lines) if line.strip()), -1)
            detail_lines = lines[first_title_index + 1 :] if first_title_index >= 0 else []
            detail = "\n".join(line.rstrip() for line in detail_lines).strip()
            self.store.update_node(
                node.id,
                title,
                detail,
                status_override or node.status,
                self.current_graph_id,
            )
            self.selected_node_id = node.id
            self.load_graph(self.current_graph_id)

        def on_closed(_popover: Gtk.Popover) -> None:
            save_note()
            if self.inline_note_popover is popover:
                self.inline_note_popover = None
            popover.unparent()

        def on_save(_button: Gtk.Button) -> None:
            save_note()
            popover.popdown()

        def on_status_clicked(_button: Gtk.Button) -> None:
            save_note("todo" if node.status == "done" else "done")
            popover.popdown()

        def on_key_pressed(
            _controller: Gtk.EventControllerKey,
            keyval: int,
            _keycode: int,
            state: Gdk.ModifierType,
        ) -> bool:
            if keyval == Gdk.KEY_Escape:
                popover.popdown()
                return True
            if keyval in {Gdk.KEY_Return, Gdk.KEY_KP_Enter} and state & Gdk.ModifierType.CONTROL_MASK:
                save_note()
                popover.popdown()
                return True
            return False

        key_controller = Gtk.EventControllerKey()
        key_controller.connect("key-pressed", on_key_pressed)
        text.add_controller(key_controller)
        save.connect("clicked", on_save)
        status_button.connect("clicked", on_status_clicked)
        popover.connect("closed", on_closed)

        self.inline_note_popover = popover
        popover.popup()
        text.grab_focus()

    def open_node_rename_dialog(self, node_id: int) -> None:
        node = self.node_by_id(node_id)
        if node is None:
            return
        self.selected_node_id = node.id
        self.canvas.set_selected_node(node.id)
        self.update_focus_view()
        self.persist_last_focus()
        dialog = Gtk.Dialog(title="Rename bubble", transient_for=self, modal=True)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Rename", Gtk.ResponseType.OK)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)
        title = Gtk.Entry()
        title.set_text(node.title)
        box.append(Gtk.Label(label="Bubble name"))
        box.append(title)
        dialog.get_content_area().append(box)
        title.connect("activate", lambda _entry: dialog.response(Gtk.ResponseType.OK))

        def on_response(_dialog: Gtk.Dialog, response: int) -> None:
            if response == Gtk.ResponseType.OK:
                self.store.update_node(
                    node.id,
                    title.get_text(),
                    node.detail,
                    node.status,
                    self.current_graph_id,
                )
                self.selected_node_id = node.id
                self.load_graph(self.current_graph_id)
            _dialog.destroy()

        dialog.connect("response", on_response)
        dialog.present()
        title.grab_focus()

def normalize_status(value: str) -> str:
    return value if value in STATUS_LABELS else "todo"


def status_from_checkbox(value: Optional[str]) -> str:
    if value in {"x", "X"}:
        return "done"
    if value == "~":
        return "doing"
    if value == "!":
        return "blocked"
    return "todo"


def checkbox_for_status(status: str) -> str:
    if status == "done":
        return "x"
    if status == "doing":
        return "~"
    if status == "blocked":
        return "!"
    return " "


class ThoughtBreakerApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_activate(self) -> None:
        window = self.props.active_window
        if window is None:
            window = ThoughtBreakerWindow(self)
        window.present()


def main() -> int:
    app = ThoughtBreakerApp()
    return app.run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
