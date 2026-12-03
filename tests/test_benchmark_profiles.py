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
               "model_path": mounted_file(file), "completion_verified": True, "gpu_ok": True, "run_id": "1" * 32}
        health = {"status": "ready", "model": ALIAS, "gpu": gpu}
        models = {"data": [{"id": ALIAS}]}
        props = {"model_path": mounted_file(file), "default_generation_settings": {"n_ctx": 4096}, "total_slots": 1}
        self.assertEqual(qualify("wsl", file, health, models, props)["model_sha256"], BRANDED_MODEL_SHA)
        for field in ("runtime_sha256", "model_sha256", "model_path", "os", "completion_verified", "layers", "run_id"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                qualify("wsl", file, health | {"gpu": gpu | {field: None}}, models, props)
        tuned = gpu | {"context": 131072, "batch": 2048, "ubatch": 512, "slots": 1,
                       "kv_banks_mib": [.75, .25], "cpu_kv_mib": 0}
        high_props = props | {"default_generation_settings": {"n_ctx": 131072}}
        high = qualify("wsl", file, health | {"gpu": tuned}, models, high_props, context=131072)
        self.assertEqual(high["engine_capacity"], {"context": 131072, "slots": 1})
        for field in ("batch", "ubatch", "slots", "kv_banks_mib", "cpu_kv_mib"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                qualify("wsl", file, health | {"gpu": tuned | {field: None}}, models, high_props, context=131072)
        for backend, path in (("native", str(file)), ("wsl", mounted_file(file))):
            matched = props | {"model_path": path}
            self.assertEqual(qualify(backend, file, health, models, matched)["engine_capacity"]["context"], 4096)
            for wrong in ({}, {"model_path": "other"}, {"total_slots": 2}, {"total_slots": True},
                          {"default_generation_settings": {"n_ctx": 131072}}):
                invalid = matched | wrong if wrong else {}
                with self.subTest(backend=backend, props=invalid), self.assertRaises(ValueError):
                    qualify(backend, file, health, models, invalid)
