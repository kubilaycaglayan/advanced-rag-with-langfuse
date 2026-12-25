"""Offline unit tests for Teacher-Generated Scene Summary Embeddings indexer."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from app.indexing.teacher_scenes import (
    cli,
    expand_scene_members,
    load_scenes_jsonl,
    scene_summary_text,
    teacher_scene_collection_name,
)


class TeacherScenesTests(unittest.TestCase):
    def test_expand_scene_members_stays_within_section_and_stops_at_next_scene(self):
        ordered = [
            {"id": f"p{i}", "book_file": "01_harbor.epub", "section": "ch1"}
            for i in range(10)
        ] + [
            {"id": "q0", "book_file": "01_harbor.epub", "section": "ch2"},
            {"id": "q1", "book_file": "01_harbor.epub", "section": "ch2"},
        ]
        scenes = [
            {"id": "s1", "title": "Arrival", "summary": "Sora arrives at the pier.", "members": ["p1"]},
            {"id": "s2", "title": "Ledger", "summary": "Kael opens the ledger.", "members": ["p5"]},
            {"id": "s3", "title": "Crossing", "summary": "The ferry departs.", "members": ["q0"]},
        ]
        expanded = expand_scene_members(scenes, ordered, max_window=6)
        # s1 anchor=p1 -> starts at p0, stops before next scene anchor p5
        self.assertEqual(expanded[0]["members"], ["p0", "p1", "p2", "p3", "p4"])
        # s2 anchor=p5 -> starts at p4, capped at max_window=6 within ch1
        self.assertEqual(expanded[1]["members"], ["p4", "p5", "p6", "p7", "p8", "p9"])
        # s3 anchor=q0 -> stays strictly inside ch2
        self.assertEqual(expanded[2]["members"], ["q0", "q1"])
        self.assertEqual(expanded[0]["anchor_members"], ["p1"])

    def test_deterministic_collection_name_and_summary_text(self):
        scenes = [{"id": "s1", "title": "Dockside", "summary": "Sora inspects the manifest.", "members": ["p1"]}]
        self.assertEqual(scene_summary_text(scenes[0]), "Dockside: Sora inspects the manifest.")
        name1 = teacher_scene_collection_name("harbor_abc", scenes)
        name2 = teacher_scene_collection_name("harbor_abc", scenes)
        self.assertEqual(name1, name2)
        self.assertTrue(name1.startswith("harbor_abc_teacher_scenes_"))

    def test_load_jsonl_and_cli_requires_confirm(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "scenes.jsonl"
            p.write_text(json.dumps({"id": "s1", "summary": "Test", "members": ["p1"]}) + "\n", encoding="utf-8")
            self.assertEqual(len(load_scenes_jsonl(p)), 1)
            with self.assertRaises(SystemExit):
                cli(["--scenes", str(p), "--collection", "harbor_abc"])


if __name__ == "__main__":
    unittest.main()
