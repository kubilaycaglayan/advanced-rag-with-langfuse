"""Export must reject stale provenance before loading or merging base weights."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from scripts.distillation.export import export
from scripts.distillation.runtime import digest


class ExportProvenance(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.training = root / "training"
        self.training.mkdir()
        (self.training / "checkpoint-2").mkdir()
        self.dataset = root / "dataset.json"
        payload = {"train": [], "validation": []}
        self.write(self.dataset, {"payload": payload, "sha256": digest(payload)})
        self.best = {"checkpoint": "checkpoint-2", "step": 2, "validation_loss": 0.4}
        for name in ("completed.json", "best.json"):
            self.write(self.training / name, self.best)
        self.write(self.training / "configuration.json", {
            "base": str(root / "base"), "dataset": str(self.dataset), "dataset_sha256": digest(payload)})
        (self.training / "progress.jsonl").write_text(
            json.dumps({"step": 1, "validation_loss": 0.5}) + "\n"
            + json.dumps({"step": 2, "validation_loss": 0.4}) + "\n")
        self.args = SimpleNamespace(training=self.training, base=root / "base", output=root / "export")

    def write(self, path, value):
        path.write_text(json.dumps(value))

    def rejects(self, reason):
        with (patch("scripts.distillation.export.check_resources"),
              patch("scripts.distillation.export.AutoModelForCausalLM.from_pretrained") as load):
            with self.assertRaisesRegex(ValueError, reason):
                export(self.args)
            load.assert_not_called()
        self.assertFalse(self.args.output.exists())

    def test_corrupted_dataset_blocks_export(self):
        self.write(self.dataset, {"payload": {"changed": True}, "sha256": "invalid"})
        self.rejects("Changed artifact")

    def test_replaced_valid_dataset_blocks_export(self):
        payload = {"changed": True}
        self.write(self.dataset, {"payload": payload, "sha256": digest(payload)})
        self.rejects("Training dataset changed")

    def test_stale_completion_marker_blocks_export(self):
        self.write(self.training / "best.json", {**self.best, "validation_loss": 0.3})
        self.rejects("differs from best")

    def test_nonminimum_checkpoint_blocks_export(self):
        with (self.training / "progress.jsonl").open("a") as stream:
            stream.write(json.dumps({"step": 3, "validation_loss": 0.2}) + "\n")
        self.rejects("not the validation minimum")
