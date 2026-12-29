"""Draft pipelines have mutable identities without weakening release protection."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from app.answering.cache_identity import answer_cache_identity
from app.pipelines.catalog import CATALOG, RELEASES, fingerprint, load_catalog, write_fingerprints
from app.pipelines.resolver import resolve


class PipelineDrafts(unittest.TestCase):
    def test_adopted_finalization_release_enables_fixes_and_preserves_previous_release(self):
        released = resolve("v2.33")
        current = resolve("v2.34")
        self.assertEqual(current.status, "released")
        self.assertEqual(current.config, released.config)
        for flag in ("full_evidence_finalization", "tool_free_budget_answer"):
            with self.subTest(flag=flag):
                self.assertFalse(getattr(released.agent_settings, flag))
                self.assertTrue(getattr(current.agent_settings, flag))
                disabled = resolve("v2.34", {flag: False})
                self.assertFalse(getattr(disabled.agent_settings, flag))
                self.assertTrue(disabled.derived)
                self.assertNotEqual(disabled.pipeline_id, current.pipeline_id)
                with self.assertRaisesRegex(ValueError, "must be bool"):
                    resolve("v2.34", {flag: "true"})

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.catalog_path = Path(self.directory.name) / "pipelines.md"
        self.releases_path = Path(self.directory.name) / "pipelines.sha256"
        self.source = CATALOG.read_text()
        self.releases_path.write_text(RELEASES.read_text())
        self.draft = deepcopy(load_catalog().get())
        self.draft.update(id="v99", status="draft")

    def catalog(self):
        self.catalog_path.write_text(self.source + '\n## Version v99\n\n```json\n'
                                     + json.dumps(self.draft, indent=2) + '\n```\n')
        return load_catalog(self.catalog_path, self.releases_path)

    def test_unsealed_draft_resolves_with_its_own_mutable_identity(self):
        first_catalog = self.catalog()
        first = resolve("v99", catalog=first_catalog)
        self.assertEqual(first.status, "draft")
        self.assertEqual(first.version_fields["pipeline_status"], "draft")
        self.assertTrue(first.pipeline_id.startswith("draft-v99-"))
        self.assertEqual(first.fingerprint, fingerprint(self.draft))
        self.assertNotIn("v99", first_catalog.releases)
        self.assertEqual(resolve(catalog=first_catalog).version, "v2.64")
        self.draft["agent"]["max_turns"] += 1
        second = resolve("v99", catalog=self.catalog())
        self.assertNotEqual(first.pipeline_id, second.pipeline_id)
        self.assertNotEqual(first.fingerprint, second.fingerprint)
        self.assertTrue(resolve("v99", {"agent_max_turns": 2}, catalog=self.catalog()).derived)

    def test_draft_cannot_be_default(self):
        self.source = self.source.replace('"default": "v2.64"', '"default": "v99"')
        with self.assertRaisesRegex(ValueError, "default must name a released pipeline"):
            self.catalog()

    def test_release_requires_a_seal_and_draft_cannot_have_one(self):
        self.draft["status"] = "released"
        with self.assertRaisesRegex(ValueError, "released version has no fingerprint"):
            self.catalog()
        self.draft["status"] = "draft"
        self.releases_path.write_text(RELEASES.read_text() + 'v99 ' + fingerprint(self.draft) + '\n')
        with self.assertRaisesRegex(ValueError, "draft.*fingerprint"):
            self.catalog()

    def test_release_writer_leaves_drafts_unsealed(self):
        self.catalog()
        write_fingerprints(self.catalog_path, self.releases_path)
        self.assertEqual(self.releases_path.read_text(), RELEASES.read_text())

    def test_teacher_index_identity_ignores_absolute_paths(self):
        with tempfile.TemporaryDirectory() as first_directory, tempfile.TemporaryDirectory() as second_directory:
            roots = [Path(first_directory), Path(second_directory)]
            for root in roots:
                (root / "events.json").write_text('{"events": []}')
                (root / "hierarchy.json").write_text('{"documents": []}')

            def overrides(root):
                return {
                    "teacher_events_path": str(root / "events.json"),
                    "teacher_hierarchy_path": str(root / "hierarchy.json"),
                }

            first = resolve("v2.51", overrides(roots[0]))
            second = resolve("v2.51", overrides(roots[1]))
            self.assertEqual(first.pipeline_id, second.pipeline_id)
            self.assertNotEqual(first.config.teacher_events_path, second.config.teacher_events_path)
            self.assertEqual(first.index["teacher_events_path"], second.index["teacher_events_path"])
            self.assertTrue(first.index["teacher_events_path"].startswith("sha256:"))
            first_scope = answer_cache_identity("Q", first, first.index["collection"])
            second_scope = answer_cache_identity("Q", second, second.index["collection"])
            self.assertEqual(first_scope["cache_key"], second_scope["cache_key"])

            (roots[1] / "events.json").write_text('{"events": [{"changed": true}]}')
            changed = resolve("v2.51", overrides(roots[1]))
            self.assertNotEqual(first.pipeline_id, changed.pipeline_id)
            changed_scope = answer_cache_identity("Q", changed, changed.index["collection"])
            self.assertNotEqual(first_scope["cache_key"], changed_scope["cache_key"])


if __name__ == "__main__":
    unittest.main()
