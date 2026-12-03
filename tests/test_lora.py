import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.training import base
from scripts.training.export import verified_adapter
from scripts.training.fit import FIXTURE, read_dataset


class LoRAGates(unittest.TestCase):
    def test_fixture_has_disjoint_splits_and_rejects_duplicate_prompts(self):
        fixture = read_dataset(FIXTURE)
        self.assertEqual((len(fixture["train"]), len(fixture["evaluation"])), (12, 6))
        fixture["evaluation"][0][0] = "  " + fixture["train"][0][0].upper()
        with TemporaryDirectory() as temp:
            file = Path(temp) / "data.json"
            file.write_text(json.dumps(fixture), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Repeated prompt"):
                read_dataset(file)

    def test_pinned_snapshot_rejects_modified_and_extra_inputs(self):
        with TemporaryDirectory() as temp, patch.object(base, "FILES", {"config.json": hashlib.sha256(b"ok").hexdigest()}):
            folder = Path(temp)
            config = folder / "config.json"
            config.write_bytes(b"ok")
            base.verify_base(folder)
            additional = folder / "tokenizer_config.json"
            additional.write_bytes(b"unexpected")
            with self.assertRaisesRegex(ValueError, "Unexpected"):
                base.verify_base(folder)
            additional.unlink()
            config.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "incorrect"):
                base.verify_base(folder)

    def test_export_rejects_tampered_adapter(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            weights = folder / "adapter_model.safetensors"
            config = folder / "adapter_config.json"
            weights.write_bytes(b"adapter fixture")
            config.write_bytes(b"{}")
            metadata = {"base": base.BASE_ID, "revision": base.REVISION, "qualified": True,
                        "adapter_sha256": base.sha256(weights), "adapter_config_sha256": base.sha256(config)}
            (folder / "qualification.json").write_text(json.dumps(metadata), encoding="utf-8")
            self.assertEqual(verified_adapter(folder), metadata)
            weights.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "Changed PEFT"):
                verified_adapter(folder)
