import unittest
from pathlib import PureWindowsPath

from runtime.config import ALIAS, BRANDED_MODEL_NAME, BRANDED_MODEL_SHA
from runtime.gpu import GPU
from runtime.hybrid_engine import BINARY_SHA, ENGINE
from tests.benchmark_backends import mounted_file, qualify
from tests.benchmark_profiles import summary


class BenchmarkMatrix(unittest.TestCase):
    def test_exact_repeated_cases_required(self):
        pp = {"n_ubatch": 512, "n_prompt": 2048, "n_gen": 0, "samples_ns": [1, 2, 3],
              "avg_ts": 1000.0, "stddev_ts": 1.0}
        tg = pp | {"n_prompt": 0, "n_gen": 128, "avg_ts": 100.0}
        values = summary([pp, tg], [512], 3)
        self.assertEqual([v["tokens_per_second"] for v in values], [100.0, 1000.0])
        for rows in ([pp], [pp, tg, pp], [pp, tg | {"samples_ns": [1]}],
                     [pp, tg | {"avg_ts": float("nan")}]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                summary(rows, [512], 3)

    def test_hybrid_measurement_requires_signed_linux_model_and_engine_evidence(self):
        file = PureWindowsPath("S:/SymonStudio/models") / BRANDED_MODEL_NAME
        gpu = {"device": GPU, "layers": [25, 25], "context": 4096, "buffers_mib": {"model": 5, "kv": 1, "compute": 1},
               "backend": ENGINE, "os": "linux", "runtime_sha256": BINARY_SHA, "model_sha256": BRANDED_MODEL_SHA,
               "model_path": mounted_file(file), "completion_verified": True}
        health = {"status": "ready", "model": ALIAS, "gpu": gpu}
        models = {"data": [{"id": ALIAS}]}
        self.assertEqual(qualify("wsl", file, health, models, {})["model_sha256"], BRANDED_MODEL_SHA)
        for field in ("runtime_sha256", "model_sha256", "model_path", "os", "completion_verified", "layers"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                qualify("wsl", file, health | {"gpu": gpu | {field: None}}, models, {})
