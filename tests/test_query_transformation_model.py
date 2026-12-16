"""The retrieval transformation model has a role-specific config name."""
from __future__ import annotations

import os
import unittest
from contextlib import nullcontext
from unittest.mock import patch

from app.pipelines.config import ResolvedPipelineConfig
from app.pipelines.resolver import resolve
from app.retrieval.queries import prompted, transform_query


class QueryTransformationModelTests(unittest.TestCase):
    def test_new_environment_variable_is_used_and_old_name_is_ignored(self):
        with patch.dict(os.environ, {"GENERATION_MODEL": "legacy-model",
                                     "QUERY_TRANSFORMATION_MODEL": "query-model"}, clear=True):
            configured = ResolvedPipelineConfig.from_mapping()
        self.assertEqual(configured.query_transformation_model.name, "query-model")

        with patch.dict(os.environ, {"GENERATION_MODEL": "legacy-model"}, clear=True):
            configured = ResolvedPipelineConfig.from_mapping()
        self.assertEqual(configured.query_transformation_model.name, "qwen3:8b")

    def test_mapping_accepts_only_the_new_name_and_manifests_it(self):
        configured = ResolvedPipelineConfig.from_mapping({"query_transformation_model": "query-model"})
        self.assertEqual(configured.query_transformation_model.name, "query-model")
        self.assertEqual(configured.manifest()["query_transformation_model"]["name"], "query-model")
        self.assertNotIn("generation_model", configured.manifest())
        with self.assertRaisesRegex(ValueError, "unknown config fields: generation_model"):
            ResolvedPipelineConfig.from_mapping({"generation_model": "legacy-model"})

    def test_immutable_catalog_versions_resolve_to_canonical_runtime_field(self):
        old = resolve("v2.29")
        current = resolve("v2.30")
        self.assertEqual(old.config.query_transformation_model, current.config.query_transformation_model)
        self.assertEqual(current.config.query_transformation_model.name, "qwen3:8b")

    def test_all_query_transformations_use_the_renamed_model(self):
        configured = ResolvedPipelineConfig.from_mapping({
            "query_transformation_model": "query-model",
            "retrieval_mode": "full",
            "expansion_count": 3,
        })
        replies = ["hypothetical passage", "alternative one\nalternative two\nalternative three", "corrected query"]
        model_keys = []

        def cached(_layer, _operation, key, *, compute, **_kwargs):
            model_keys.append(key["model"])
            return compute()

        with patch("app.retrieval.queries.local_generate", side_effect=replies) as generate, \
             patch("app.retrieval.queries._cache_value", side_effect=cached), \
             patch("app.retrieval.queries._observe", return_value=nullcontext(None)), \
             patch("app.retrieval.queries._update"):
            result = transform_query("Question?", configured)

        self.assertEqual(result, ("hypothetical passage",
                                  ["alternative one", "alternative two", "alternative three"],
                                  "corrected query"))
        self.assertEqual(model_keys, ["query-model"] * 3)
        self.assertEqual([call.args[1] for call in generate.call_args_list], ["query-model"] * 3)

    def test_prompted_generation_uses_the_renamed_model(self):
        configured = ResolvedPipelineConfig.from_mapping({"query_transformation_model": "query-model"})
        with patch("app.retrieval.queries.local_generate", return_value="translated") as generate:
            answer = prompted("hyde_system", "question", configured, "translation")
        self.assertEqual(answer, "translated")
        self.assertEqual(generate.call_args.args[1], "query-model")


if __name__ == "__main__":
    unittest.main()
