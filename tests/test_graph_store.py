import tempfile
import unittest
from pathlib import Path
from unittest import mock

import thought_breaker


class GraphStoreTests(unittest.TestCase):
    def test_note_survives_save_and_store_restart(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            data_home = Path(temporary_directory)
            with mock.patch.object(thought_breaker, "user_data_home", return_value=data_home):
                store = thought_breaker.GraphStore()
                graph_id = store.create_graph("New Thought Map")
                node_id = store.add_node(
                    graph_id,
                    "New sticky note",
                    "",
                    "todo",
                    400,
                    300,
                )
                store.update_node(
                    node_id,
                    "Saved sticky",
                    "[ ] persisted task",
                    "todo",
                    graph_id,
                )

                restarted_store = thought_breaker.GraphStore()
                saved_node = next(
                    node
                    for node in restarted_store.nodes(graph_id)
                    if node.id == node_id
                )

            self.assertEqual(saved_node.title, "Saved sticky")
            self.assertEqual(saved_node.detail, "[ ] persisted task")

    def test_graph_rename_removes_stale_files_for_same_id(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            data_home = Path(temporary_directory)
            with mock.patch.object(thought_breaker, "user_data_home", return_value=data_home):
                store = thought_breaker.GraphStore()
                graph_id = store.create_graph("Original title")
                goal = next(node for node in store.nodes(graph_id) if node.is_goal)
                store.update_node(
                    goal.id,
                    "Renamed title",
                    goal.detail,
                    goal.status,
                    graph_id,
                )
                graph_files = [
                    path
                    for path in store.graph_dir.glob("graph-*.md")
                    if store.graph_id_for_path(path) == graph_id
                ]

            self.assertEqual([path.name for path in graph_files], [f"graph-{graph_id}-renamed-title.md"])

    def test_done_main_thought_moves_project_to_archive(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            data_home = Path(temporary_directory)
            with mock.patch.object(thought_breaker, "user_data_home", return_value=data_home):
                store = thought_breaker.GraphStore()
                graph_id = store.create_graph("Finished Project")
                goal = next(node for node in store.nodes(graph_id) if node.is_goal)

                archived = store.update_node(
                    goal.id,
                    goal.title,
                    goal.detail,
                    "done",
                    graph_id,
                )

                active_ids = {graph.id for graph in store.list_graphs()}
                finished_projects = store.list_archived_graphs()
                archived_goal = next(
                    node
                    for node in store.nodes(graph_id)
                    if node.is_goal
                )
                archived_paths = list(store.archive_dir.glob("graph-*.md"))

            self.assertTrue(archived)
            self.assertNotIn(graph_id, active_ids)
            self.assertEqual(
                [(graph.id, graph.title) for graph in finished_projects],
                [(graph_id, "Finished Project")],
            )
            self.assertEqual(archived_goal.status, "done")
            self.assertEqual(len(archived_paths), 1)
            self.assertIn("# Finished Project", archived_paths[0].read_text(encoding="utf-8"))

    def test_archived_project_id_is_not_reused(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            data_home = Path(temporary_directory)
            with mock.patch.object(thought_breaker, "user_data_home", return_value=data_home):
                store = thought_breaker.GraphStore()
                graph_id = store.create_graph("Finished Project")
                goal = next(node for node in store.nodes(graph_id) if node.is_goal)
                store.update_node(goal.id, goal.title, goal.detail, "done", graph_id)

                next_graph_id = store.create_graph("Next Project")

            self.assertGreater(next_graph_id, graph_id)

    def test_store_restart_archives_finished_markdown_project(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            data_home = Path(temporary_directory)
            with mock.patch.object(thought_breaker, "user_data_home", return_value=data_home):
                store = thought_breaker.GraphStore()
                graph_id = store.create_graph("Finished on Disk")
                goal = next(node for node in store.nodes(graph_id) if node.is_goal)
                _title, nodes, edges = store.read_graph(graph_id)
                nodes = [
                    thought_breaker.Node(
                        node.id,
                        node.graph_id,
                        node.title,
                        node.detail,
                        "done" if node.id == goal.id else node.status,
                        node.x,
                        node.y,
                        node.is_goal,
                    )
                    for node in nodes
                ]
                store.write_graph(graph_id, "Finished on Disk", nodes, edges)

                restarted_store = thought_breaker.GraphStore()

                active_ids = {graph.id for graph in restarted_store.list_graphs()}
                archived_ids = {
                    restarted_store.graph_id_for_path(path)
                    for path in restarted_store.archive_dir.glob("graph-*.md")
                }

            self.assertNotIn(graph_id, active_ids)
            self.assertIn(graph_id, archived_ids)

    def test_macos_v2_migration_imports_legacy_projects_after_target_exists(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            home = Path(temporary_directory)
            native_data_home = home / "Library" / "Application Support"
            target_app_dir = native_data_home / thought_breaker.APP_SLUG
            legacy_app_dir = native_data_home / thought_breaker.LEGACY_APP_SLUG
            legacy_graph_path = legacy_app_dir / "graphs" / "graph-1-stored-project.md"

            thought_breaker.atomic_write_text(
                legacy_graph_path,
                "\n".join(
                    [
                        "# Stored Project",
                        "",
                        "- [ ] Stored Project {#1 goal x=760 y=260}",
                        "  > Imported note",
                        "",
                    ]
                ),
            )

            source_dirs = [target_app_dir, legacy_app_dir]
            with (
                mock.patch.object(thought_breaker.sys, "platform", "darwin"),
                mock.patch.object(
                    thought_breaker,
                    "user_data_home",
                    return_value=native_data_home,
                ),
                mock.patch.object(
                    thought_breaker,
                    "previous_macos_app_dirs",
                    return_value=source_dirs,
                ),
            ):
                target_graph_dir = target_app_dir / "graphs"
                thought_breaker.atomic_write_text(
                    target_graph_dir / "graph-1-existing-project.md",
                    "\n".join(
                        [
                            "# Existing Project",
                            "",
                            "- [ ] Existing Project {#1 goal x=760 y=260}",
                            "",
                        ]
                    ),
                )
                thought_breaker.atomic_write_text(
                    target_app_dir / ".migrated-macos-xdg-v1",
                    "An earlier migration already ran.\n",
                )

                store = thought_breaker.GraphStore()
                graph_titles = [graph.title for graph in store.list_graphs()]

            self.assertIn("Existing Project", graph_titles)
            self.assertIn("Stored Project", graph_titles)
            self.assertTrue(
                (target_app_dir / thought_breaker.MACOS_DATA_MIGRATION_MARKER).exists()
            )


if __name__ == "__main__":
    unittest.main()
