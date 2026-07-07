#!/usr/bin/env python3
"""
Quest Graph - a bubble-style branching task planner.

Run:
    python3 quest_graph.py

Dependencies on Fedora:
    sudo dnf install python3-gobject gtk4 libadwaita

Dependencies on Ubuntu/Debian:
    sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
"""

from __future__ import annotations

import math
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402


APP_ID = "io.github.example.QuestGraph"
APP_NAME = "Quest Graph"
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
    "todo": ((0.93, 0.95, 0.97), (0.63, 0.70, 0.78), (0.12, 0.16, 0.21)),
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
        self.app_dir = data_home / "quest-graph"
        self.graph_dir = self.app_dir / "graphs"
        self.graph_dir.mkdir(parents=True, exist_ok=True)
        self.setup()

    def setup(self) -> None:
        if not self.list_graphs():
            self.seed_graph()

    def seed_graph(self) -> int:
        graph_id = self.next_graph_id()
        nodes = [
            Node(graph_id=graph_id, id=1, title="Finish main goal", detail="Everything merges here.", status="doing", x=820, y=260, is_goal=True),
            Node(graph_id=graph_id, id=2, title="Core work", detail="The main trunk of the task.", status="doing", x=560, y=260, is_goal=False),
            Node(graph_id=graph_id, id=3, title="Research path", detail="Explore options before committing.", status="todo", x=315, y=150, is_goal=False),
            Node(graph_id=graph_id, id=4, title="Prototype branch", detail="Try the rough version quickly.", status="todo", x=315, y=260, is_goal=False),
            Node(graph_id=graph_id, id=5, title="Polish branch", detail="Clean up before merging.", status="todo", x=315, y=370, is_goal=False),
            Node(graph_id=graph_id, id=6, title="Merge checkpoint", detail="Bring branches back together.", status="todo", x=560, y=370, is_goal=False),
        ]
        edges = [
            Edge(id=1, graph_id=graph_id, from_node_id=3, to_node_id=2),
            Edge(id=2, graph_id=graph_id, from_node_id=4, to_node_id=2),
            Edge(id=3, graph_id=graph_id, from_node_id=5, to_node_id=6),
            Edge(id=4, graph_id=graph_id, from_node_id=6, to_node_id=1),
            Edge(id=5, graph_id=graph_id, from_node_id=2, to_node_id=1),
        ]
        self.write_graph(graph_id, "Main Goal", nodes, edges)
        return graph_id

    def list_graphs(self) -> list[Graph]:
        graphs: list[Graph] = []
        for path in sorted(self.graph_dir.glob("graph-*.md")):
            graph_id = self.graph_id_for_path(path)
            if graph_id is None:
                continue
            title, _nodes, _edges = self.parse_graph(path, graph_id, persist_missing_ids=False)
            graphs.append(Graph(id=graph_id, title=title))
        return sorted(graphs, key=lambda graph: graph.id)

    def create_graph(self, title: str) -> int:
        title = title.strip() or "New Goal"
        graph_id = self.next_graph_id()
        node = Node(id=1, graph_id=graph_id, title=title, detail="Main goal", status="todo", x=760, y=260, is_goal=True)
        self.write_graph(graph_id, title, [node], [])
        return graph_id

    def rename_graph(self, graph_id: int, title: str) -> None:
        title = title.strip() or "Untitled Goal"
        _old_title, nodes, edges = self.read_graph(graph_id)
        self.write_graph(graph_id, title, nodes, edges)

    def nodes(self, graph_id: int) -> list[Node]:
        _title, nodes, _edges = self.read_graph(graph_id)
        return nodes

    def edges(self, graph_id: int) -> list[Edge]:
        _title, _nodes, edges = self.read_graph(graph_id)
        return edges

    def goal_node_id(self, graph_id: int) -> Optional[int]:
        for node in self.nodes(graph_id):
            if node.is_goal:
                return node.id
        return None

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

    def add_edge(self, graph_id: int, from_node_id: int, to_node_id: int) -> None:
        if from_node_id == to_node_id:
            return
        graph_title, nodes, edges = self.read_graph(graph_id)
        if from_node_id not in {node.id for node in nodes} or to_node_id not in {node.id for node in nodes}:
            return
        if not any(edge.from_node_id == from_node_id and edge.to_node_id == to_node_id for edge in edges):
            edges.append(Edge(id=len(edges) + 1, graph_id=graph_id, from_node_id=from_node_id, to_node_id=to_node_id))
            self.write_graph(graph_id, graph_title, nodes, edges)

    def merge_node_to_goal(self, graph_id: int, node_id: int) -> bool:
        goal_id = self.goal_node_id(graph_id)
        if goal_id is None or goal_id == node_id:
            return False
        self.add_edge(graph_id, node_id, goal_id)
        return True

    def read_graph(self, graph_id: int) -> tuple[str, list[Node], list[Edge]]:
        path = self.path_for_graph(graph_id)
        title, nodes, edges = self.parse_graph(path, graph_id, persist_missing_ids=True)
        return title, nodes, edges

    def path_for_graph(self, graph_id: int) -> Path:
        return self.graph_dir / f"graph-{graph_id}.md"

    def next_graph_id(self) -> int:
        ids = [graph.id for graph in self.list_graphs()]
        return max(ids, default=0) + 1

    def next_node_id(self, nodes: list[Node]) -> int:
        return max((node.id for node in nodes), default=0) + 1

    def graph_id_for_path(self, path: Path) -> Optional[int]:
        match = re.fullmatch(r"graph-(\d+)\.md", path.name)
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
        path = self.path_for_graph(graph_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        node_by_id = {node.id: node for node in nodes}
        primary_parent = self.primary_parent_map(nodes, edges)
        children: dict[Optional[int], list[Node]] = {}
        for node in nodes:
            children.setdefault(primary_parent.get(node.id), []).append(node)
        for child_nodes in children.values():
            child_nodes.sort(key=lambda node: (node.y, node.x, node.id))

        lines = [
            f"# {title.strip() or 'Untitled Goal'}",
            "",
            "<!-- Edit this file directly. Nested child steps flow into their parent step. -->",
            "<!-- Status: [ ] todo, [~] doing, [x] done, [!] blocked. Metadata keeps graph positions. -->",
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
        self.link_source_id: Optional[int] = None
        self.focus_node_id: Optional[int] = None
        self.zoom = 1.0
        self.offset_x = 90.0
        self.offset_y = 80.0
        self.drag_node_id: Optional[int] = None
        self.drag_start_node: tuple[float, float] = (0, 0)
        self.drag_start_offset: tuple[float, float] = (0, 0)
        self.drag_mode = "pan"
        self.on_node_clicked: Optional[Callable[[int], None]] = None
        self.on_blank_clicked: Optional[Callable[[], None]] = None
        self.on_node_moved: Optional[Callable[[int, float, float], None]] = None
        self.on_node_edit_requested: Optional[Callable[[int], None]] = None
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_draw_func(self.draw)

        click = Gtk.GestureClick()
        click.set_button(1)
        click.connect("pressed", self.on_click_pressed)
        self.add_controller(click)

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
        self.queue_draw()

    def set_selected_node(self, node_id: Optional[int]) -> None:
        self.selected_node_id = node_id if node_id in self.nodes else None
        self.queue_draw()

    def set_link_source(self, node_id: Optional[int]) -> None:
        self.link_source_id = node_id if node_id in self.nodes else None
        self.queue_draw()

    def set_focus_node(self, node_id: Optional[int]) -> None:
        self.focus_node_id = node_id if node_id in self.nodes else None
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
            return 218, 96
        if "merge" in node.title.casefold():
            return 188, 82
        return 176, 78

    def node_bounds(self, node: Node) -> tuple[float, float, float, float]:
        width, height = self.node_size(node)
        return node.x - width / 2, node.y - height / 2, width, height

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
            if self.on_node_clicked is not None:
                self.on_node_clicked(hit)
            if n_press >= 2 and self.on_node_edit_requested is not None:
                self.on_node_edit_requested(hit)
            return
        if self.on_blank_clicked is not None:
            self.on_blank_clicked()

    def on_drag_begin(self, _gesture: Gtk.GestureDrag, x: float, y: float) -> None:
        hit = self.hit_node(x, y)
        self.drag_node_id = hit
        if hit is not None and hit in self.nodes:
            self.drag_mode = "node"
            node = self.nodes[hit]
            self.drag_start_node = (node.x, node.y)
        else:
            self.drag_mode = "pan"
            self.drag_start_offset = (self.offset_x, self.offset_y)

    def on_drag_update(self, _gesture: Gtk.GestureDrag, dx: float, dy: float) -> None:
        if self.drag_mode == "node" and self.drag_node_id in self.nodes:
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
        if self.drag_mode == "node" and self.drag_node_id in self.nodes and self.on_node_moved is not None:
            node = self.nodes[self.drag_node_id]
            self.on_node_moved(node.id, node.x, node.y)
        self.drag_node_id = None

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
        color = (0.20, 0.28, 0.36)
        if source.status == "done":
            color = (0.16, 0.46, 0.24)
        if source.id == self.link_source_id or target.id == self.link_source_id:
            color = (0.12, 0.36, 0.78)
        cr.set_source_rgba(*color, 0.72)
        cr.set_line_width(4 / self.zoom)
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

    def draw_node(self, cr, node: Node) -> None:
        x, y, width, height = self.node_bounds(node)
        fill, stroke, text = STATUS_COLORS.get(node.status, STATUS_COLORS["todo"])
        if node.is_goal:
            fill = (0.98, 0.92, 0.73)
            stroke = (0.70, 0.48, 0.12)
            text = (0.20, 0.13, 0.03)
        if node.id == self.selected_node_id:
            self.round_rect(cr, x - 7, y - 7, width + 14, height + 14, 32)
            cr.set_source_rgba(0.09, 0.32, 0.74, 0.18)
            cr.fill()
        if node.id == self.link_source_id:
            self.round_rect(cr, x - 11, y - 11, width + 22, height + 22, 36)
            cr.set_source_rgba(0.09, 0.32, 0.74, 0.28)
            cr.fill()

        self.round_rect(cr, x, y, width, height, height / 2)
        cr.set_source_rgb(*fill)
        cr.fill_preserve()
        cr.set_source_rgb(*stroke)
        cr.set_line_width(3 / self.zoom)
        cr.stroke()

        title = node.title if len(node.title) <= 22 else node.title[:19] + "..."
        sub = STATUS_LABELS.get(node.status, "Todo")
        if node.is_goal:
            sub = "MAIN GOAL"
        elif "merge" in node.title.casefold():
            sub = "MERGE"

        cr.select_font_face("Sans", 0, 1)
        cr.set_source_rgb(*text)
        cr.set_font_size(16)
        title_extents = cr.text_extents(title)
        cr.move_to(node.x - title_extents.width / 2, node.y - 6)
        cr.show_text(title)
        cr.set_font_size(10)
        sub_extents = cr.text_extents(sub)
        cr.move_to(node.x - sub_extents.width / 2, node.y + 18)
        cr.show_text(sub)

    def round_rect(self, cr, x: float, y: float, width: float, height: float, radius: float) -> None:
        radius = min(radius, width / 2, height / 2)
        cr.new_sub_path()
        cr.arc(x + width - radius, y + radius, radius, -math.pi / 2, 0)
        cr.arc(x + width - radius, y + height - radius, radius, 0, math.pi / 2)
        cr.arc(x + radius, y + height - radius, radius, math.pi / 2, math.pi)
        cr.arc(x + radius, y + radius, radius, math.pi, 3 * math.pi / 2)
        cr.close_path()


class QuestGraphWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title=APP_NAME)
        self.set_default_size(DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT)
        self.store = GraphStore()
        graphs = self.store.list_graphs()
        self.current_graph_id = graphs[0].id
        self.nodes: list[Node] = []
        self.edges: list[Edge] = []
        self.selected_node_id: Optional[int] = None
        self.link_source_id: Optional[int] = None
        self.focus_mode = False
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
        subtitle = Gtk.Label(label="Turn a large project into the next small doable step.")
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

        toolbar = Gtk.FlowBox()
        toolbar.set_selection_mode(Gtk.SelectionMode.NONE)
        toolbar.set_column_spacing(6)
        toolbar.set_row_spacing(6)
        toolbar.set_max_children_per_line(24)
        toolbar.set_hexpand(True)
        workspace.append(toolbar)

        self.quick_step_entry = Gtk.Entry()
        self.quick_step_entry.set_placeholder_text("Next small step")
        self.quick_step_entry.set_size_request(240, -1)
        self.quick_step_entry.connect("activate", self.on_quick_add_step)
        quick_add = Gtk.Button(label="Add Step")
        quick_add.connect("clicked", self.on_quick_add_step)
        self.next_step_label = Gtk.Label(label="")
        self.next_step_label.set_width_chars(24)
        self.next_step_label.set_xalign(0)
        add_branch = Gtk.Button(label="Break Down")
        add_branch.connect("clicked", self.on_add_branch)
        self.start_next_button = Gtk.Button(label="Start Next")
        self.start_next_button.connect("clicked", self.on_start_next)
        mark_done = Gtk.Button(label="Mark Done")
        mark_done.connect("clicked", self.on_mark_done)
        for widget in (
            self.quick_step_entry,
            quick_add,
            self.next_step_label,
            self.start_next_button,
            add_branch,
            mark_done,
        ):
            toolbar.append(widget)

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
        self.canvas.on_node_moved = self.on_canvas_node_moved
        self.canvas.on_node_edit_requested = self.open_node_dialog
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
        right_tools.append(self.icon_button("document-edit-symbolic", "Rename project", self.on_rename_graph))
        right_tools.append(self.icon_button("text-x-generic-symbolic", "Edit Markdown file", self.on_show_markdown_path))
        right_tools.append(self.icon_button("document-revert-symbolic", "Reload Markdown", self.on_reload_markdown))
        right_tools.append(self.icon_button("accessories-text-editor-symbolic", "Edit selected step", lambda _button: self.open_selected_node_dialog()))
        right_tools.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        right_tools.append(self.icon_button("list-add-symbolic", "Add loose bubble", self.on_add_free_node))
        right_tools.append(self.icon_button("media-playlist-repeat-symbolic", "Add checkpoint", self.on_add_merge))
        self.link_button = self.icon_toggle_button("insert-link-symbolic", "Link mode")
        self.link_button.connect("toggled", self.on_link_toggled)
        right_tools.append(self.link_button)
        self.focus_button = self.icon_toggle_button("view-fullscreen-symbolic", "Focus view")
        self.focus_button.connect("toggled", self.on_focus_toggled)
        right_tools.append(self.focus_button)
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
        ids = {node.id for node in self.nodes}
        if self.selected_node_id not in ids:
            goal = next((node for node in self.nodes if node.is_goal), None)
            self.selected_node_id = goal.id if goal is not None else None
        self.canvas.set_graph(self.nodes, self.edges, self.selected_node_id)
        self.update_focus_view()
        if fit:
            GLib.idle_add(lambda: (self.canvas.fit_to_nodes(), False)[1])
        self.update_next_step()
        self.sync_markdown_editor_with_graph(graph_id)

    def node_by_id(self, node_id: Optional[int]) -> Optional[Node]:
        if node_id is None:
            return None
        return next((node for node in self.nodes if node.id == node_id), None)

    def goal_node(self) -> Optional[Node]:
        return next((node for node in self.nodes if node.is_goal), None)

    def incoming_source_ids(self, node_id: int) -> list[int]:
        return [edge.from_node_id for edge in self.edges if edge.to_node_id == node_id]

    def ready_nodes(self) -> list[Node]:
        done_ids = {node.id for node in self.nodes if node.status == "done"}
        ready: list[Node] = []
        for node in self.nodes:
            if node.is_goal or node.status in {"done", "blocked"}:
                continue
            sources = self.incoming_source_ids(node.id)
            if all(source_id in done_ids for source_id in sources):
                ready.append(node)
        doing = [node for node in ready if node.status == "doing"]
        todo = [node for node in ready if node.status == "todo"]
        return sorted(doing, key=lambda item: (item.x, item.y, item.id)) + sorted(todo, key=lambda item: (item.x, item.y, item.id))

    def suggested_next_node(self) -> Optional[Node]:
        ready = self.ready_nodes()
        if ready:
            return ready[0]
        goal = self.goal_node()
        if goal is not None and goal.status != "done":
            return goal
        return None

    def update_next_step(self) -> None:
        if not hasattr(self, "next_step_label"):
            return
        node = self.suggested_next_node()
        if node is None:
            self.next_step_label.set_text("Everything visible is done.")
            self.start_next_button.set_sensitive(False)
            return
        prefix = "Continue" if node.status == "doing" else "Next"
        self.next_step_label.set_text(f"{prefix}: {node.title}")
        self.start_next_button.set_sensitive(True)

    def replace_node_locally(self, updated: Node) -> None:
        self.nodes = [updated if node.id == updated.id else node for node in self.nodes]
        self.canvas.set_graph(self.nodes, self.edges, self.selected_node_id)
        self.update_focus_view()

    def update_focus_view(self) -> None:
        if not hasattr(self, "canvas"):
            return
        self.canvas.set_focus_node(self.selected_node_id if self.focus_mode else None)

    def on_graph_row_selected(self, _listbox: Gtk.ListBox, row: Optional[Gtk.ListBoxRow]) -> None:
        if self.loading_graph_list or row is None:
            return
        graph_id = getattr(row, "graph_id", None)
        if not isinstance(graph_id, int):
            return
        if graph_id != self.current_graph_id:
            self.selected_node_id = None
            self.link_source_id = None
            self.link_button.set_active(False)
            self.load_graph(graph_id, fit=True)

    def on_new_graph(self, _button: Gtk.Button) -> None:
        graph_id = self.store.create_graph("New Goal")
        self.current_graph_id = graph_id
        self.selected_node_id = None
        self.refresh_graphs()
        self.load_graph(graph_id, fit=True)

    def on_rename_graph(self, _button: Gtk.Button) -> None:
        graph = next((item for item in self.store.list_graphs() if item.id == self.current_graph_id), None)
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

        def on_response(_dialog: Gtk.Dialog, response: int) -> None:
            if response == Gtk.ResponseType.OK:
                self.store.rename_graph(self.current_graph_id, entry.get_text())
                self.refresh_graphs()
                self.load_graph(self.current_graph_id)
            _dialog.destroy()

        dialog.connect("response", on_response)
        dialog.present()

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
        reload_button = Gtk.Button(label="Reload File")
        reload_button.connect("clicked", self.on_reload_markdown_editor)
        graph_button = Gtk.Button(label="Graph")
        graph_button.connect("clicked", self.on_show_graph_tab)
        self.markdown_close_button = Gtk.Button(label="Close")
        self.markdown_close_button.connect("clicked", self.on_close_markdown_editor)
        self.markdown_path_label = Gtk.Label(label="")
        self.markdown_path_label.set_xalign(0)
        self.markdown_path_label.set_hexpand(True)

        controls.append(self.markdown_save_button)
        controls.append(reload_button)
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
        self.current_graph_id = graph_id
        self.set_markdown_dirty(False)
        self.refresh_graphs()
        self.load_graph(graph_id, fit=True)
        self.load_markdown_editor_from_disk(force=True)
        return True

    def on_reload_markdown_editor(self, _button: Gtk.Button) -> None:
        self.load_markdown_editor_from_disk(force=True)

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

    def on_reload_markdown(self, _button: Gtk.Button) -> None:
        self.refresh_graphs()
        self.load_graph(self.current_graph_id, fit=True)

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

    def target_for_new_step(self) -> Optional[Node]:
        return self.node_by_id(self.selected_node_id) or self.goal_node()

    def new_step_position(self, target: Node) -> tuple[float, float]:
        incoming = [edge for edge in self.edges if edge.to_node_id == target.id]
        offset = ((len(incoming) % 7) - 3) * 82
        return target.x - 275, target.y + offset

    def add_step_to_target(self, title: str, target: Node) -> int:
        x, y = self.new_step_position(target)
        node_id = self.store.add_node(self.current_graph_id, title, "", "todo", x, y, False)
        self.store.add_edge(self.current_graph_id, node_id, target.id)
        self.selected_node_id = node_id
        self.load_graph(self.current_graph_id)
        return node_id

    def on_quick_add_step(self, *_args) -> None:
        title = self.quick_step_entry.get_text().strip()
        if not title:
            return
        target = self.target_for_new_step()
        if target is None:
            return
        self.quick_step_entry.set_text("")
        self.add_step_to_target(title, target)

    def on_start_next(self, _button: Gtk.Button) -> None:
        node = self.suggested_next_node()
        if node is None:
            return
        if node.status == "todo":
            self.store.update_node(node.id, node.title, node.detail, "doing", self.current_graph_id)
        self.selected_node_id = node.id
        self.load_graph(self.current_graph_id)

    def on_focus_next(self, _button: Gtk.Button) -> None:
        node = self.suggested_next_node()
        if node is None:
            return
        self.selected_node_id = node.id
        self.focus_mode = True
        self.focus_button.set_active(True)
        self.load_graph(self.current_graph_id, fit=True)

    def on_canvas_node_clicked(self, node_id: int) -> None:
        if self.link_button.get_active():
            if self.link_source_id is None:
                self.link_source_id = node_id
                self.selected_node_id = node_id
            elif self.link_source_id != node_id:
                self.store.add_edge(self.current_graph_id, self.link_source_id, node_id)
                self.link_source_id = None
                self.link_button.set_active(False)
                self.load_graph(self.current_graph_id)
            self.canvas.set_link_source(self.link_source_id)
        else:
            self.selected_node_id = node_id
        self.canvas.set_selected_node(self.selected_node_id)
        self.update_focus_view()

    def on_canvas_blank_clicked(self) -> None:
        if self.link_button.get_active():
            self.link_source_id = None
            self.canvas.set_link_source(None)
            return
        self.selected_node_id = None
        self.canvas.set_selected_node(None)
        self.update_focus_view()

    def on_canvas_node_moved(self, node_id: int, x: float, y: float) -> None:
        self.store.move_node(node_id, x, y, self.current_graph_id)
        self.load_graph(self.current_graph_id)

    def on_link_toggled(self, button: Gtk.ToggleButton) -> None:
        if button.get_active():
            self.link_source_id = self.selected_node_id
        else:
            self.link_source_id = None
        self.canvas.set_link_source(self.link_source_id)

    def on_focus_toggled(self, button: Gtk.ToggleButton) -> None:
        self.focus_mode = button.get_active()
        self.update_focus_view()
        if self.focus_mode:
            self.canvas.fit_to_nodes()

    def on_add_free_node(self, _button: Gtk.Button) -> None:
        view_x = self.canvas.get_allocated_width() / 2
        view_y = self.canvas.get_allocated_height() / 2
        x, y = self.canvas.screen_to_world(view_x, view_y)
        node_id = self.store.add_node(self.current_graph_id, "New bubble", "", "todo", x, y, False)
        self.selected_node_id = node_id
        self.load_graph(self.current_graph_id)

    def on_add_branch(self, _button: Gtk.Button) -> None:
        target = self.target_for_new_step()
        if target is None:
            self.on_add_free_node(_button)
            return
        self.add_step_to_target("New small step", target)

    def on_add_merge(self, _button: Gtk.Button) -> None:
        target = self.node_by_id(self.selected_node_id)
        if target is None:
            self.on_add_free_node(_button)
            return
        node_id = self.store.add_node(
            self.current_graph_id,
            "Merge checkpoint",
            "Connect branches into this bubble, then merge it forward.",
            "todo",
            target.x - 250,
            target.y + 150,
            False,
        )
        self.store.add_edge(self.current_graph_id, node_id, target.id)
        self.selected_node_id = node_id
        self.load_graph(self.current_graph_id)

    def on_mark_done(self, _button: Gtk.Button) -> None:
        node = self.node_by_id(self.selected_node_id)
        if node is None:
            return
        self.store.update_node(node.id, node.title, node.detail, "done", self.current_graph_id)
        self.store.merge_node_to_goal(self.current_graph_id, node.id)
        self.load_graph(self.current_graph_id)

    def on_delete_node(self, _button: Gtk.Button) -> None:
        node = self.node_by_id(self.selected_node_id)
        if node is None:
            return
        if node.is_goal:
            return
        self.store.delete_node(node.id, self.current_graph_id)
        self.selected_node_id = None
        self.load_graph(self.current_graph_id)

    def on_zoom_reset(self, _button: Gtk.Button) -> None:
        self.canvas.zoom = 1.0
        self.canvas.offset_x = 90
        self.canvas.offset_y = 80
        self.canvas.queue_draw()

    def open_selected_node_dialog(self) -> None:
        if self.selected_node_id is not None:
            self.open_node_dialog(self.selected_node_id)

    def open_node_dialog(self, node_id: int) -> None:
        node = self.node_by_id(node_id)
        if node is None:
            return
        dialog = Gtk.Dialog(title="Edit bubble", transient_for=self, modal=True)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Save", Gtk.ResponseType.OK)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)
        title = Gtk.Entry()
        title.set_text(node.title)
        detail = Gtk.TextView()
        detail.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        detail.get_buffer().set_text(node.detail)
        status = Gtk.ComboBoxText()
        for key, label in STATUS_LABELS.items():
            status.append(key, label)
        status.set_active_id(node.status)
        box.append(Gtk.Label(label="Title"))
        box.append(title)
        box.append(Gtk.Label(label="Status"))
        box.append(status)
        box.append(Gtk.Label(label="Notes"))
        box.append(detail)
        dialog.get_content_area().append(box)

        def on_response(_dialog: Gtk.Dialog, response: int) -> None:
            if response == Gtk.ResponseType.OK:
                start, end = detail.get_buffer().get_bounds()
                new_status = status.get_active_id() or node.status
                self.store.update_node(
                    node.id,
                    title.get_text(),
                    detail.get_buffer().get_text(start, end, True),
                    new_status,
                    self.current_graph_id,
                )
                if new_status == "done":
                    self.store.merge_node_to_goal(self.current_graph_id, node.id)
                self.load_graph(self.current_graph_id)
            _dialog.destroy()

        dialog.connect("response", on_response)
        dialog.present()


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


class QuestGraphApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_activate(self) -> None:
        window = self.props.active_window
        if window is None:
            window = QuestGraphWindow(self)
        window.present()


def main() -> int:
    app = QuestGraphApp()
    return app.run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
