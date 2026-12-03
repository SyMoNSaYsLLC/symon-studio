import unittest

from runtime import hybrid_engine as engine
from runtime.config import ALIAS
from runtime.gpu import GPU
from tests.live_hybrid_browser import check_answer
from tests.live_targets import hybrid_evidence


class HybridBrowserChecks(unittest.TestCase):
    def test_rejects_wrong_color_or_arithmetic(self):
        check_answer("It is blue.", "blue")
        check_answer("7 times 8 equals 56.", None)
        for text, color in (("Red and blue", "red"), ("greenish", "green"), ("7 times 8 is 54.", None)):
            with self.subTest(text=text), self.assertRaises(ValueError):
                check_answer(text, color)

    def test_only_qualified_linux_records_are_accepted(self):
        for alias in (ALIAS, engine.VISION):
            is_vision = alias == engine.VISION
            layers = 33 if is_vision else 25
            proof = {"os": "linux", "backend": engine.ENGINE, "runtime_sha256": engine.BINARY_SHA,
                     "device": GPU, "layers": [layers, layers], "context": 4096, "gpu_ok": True,
                     "completion_verified": True, "model_path": "/mnt/s/models/example.gguf",
                     "run_id": "1" * 32, "buffers_mib": {"kv": 20, "compute": 100, "model": 400},
                     "projector_device": "CUDA0" if is_vision else None, **engine.pins(alias)}
            health = {"model": alias, "status": "ready", "accepts_image": is_vision, "gpu": proof}
            self.assertEqual(hybrid_evidence(health, alias), proof)
            invalid = ["os", "runtime_sha256", "model_sha256", "run_id", "gpu_ok", "completion_verified", "layers"]
            if is_vision:
                invalid += ["projector_sha256", "projector_device"]
            for key in invalid:
                with self.subTest(alias=alias, key=key), self.assertRaises(ValueError):
                    hybrid_evidence(health | {"gpu": proof | {key: None}}, alias)
