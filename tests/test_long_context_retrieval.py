import hashlib
from pathlib import Path
import tempfile
import unittest

from tests.long_context_retrieval import GPU, MARKER, RECORDS, check_retrieval, gpu_samples, ledger


class LongContextAcceptance(unittest.TestCase):
    def test_both_cache_and_token_counters_must_agree(self):
        result = {"exact": True, "finish": "stop", "usage": {"prompt_tokens": 120054, "completion_tokens": 77,
                  "prompt_tokens_details": {"cached_tokens": 0}},
                  "engine_timings": {"prompt_n": 120054, "predicted_n": 77, "cache_n": 0}}
        check_retrieval(result, 119987)
        with self.assertRaisesRegex(ValueError, "tokenized ledger"):
            check_retrieval(result, 118800)
        for key, value in (("cache_n", 4096), ("prompt_n", 119000), ("predicted_n", 55)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                check_retrieval(result | {"engine_timings": result["engine_timings"] | {key: value}})

    def test_midpoint_and_workload_match_the_qualified_ledger(self):
        prompt = ledger()
        self.assertEqual(prompt.count(MARKER), 1)
        self.assertIn(MARKER, prompt.splitlines()[1 + RECORDS // 2])
        self.assertEqual(hashlib.sha256(prompt.encode()).hexdigest(),
                         "ef39935a02a14d16ecc44b9e2f628d94d71c0ae9a1419f9be3e5d742a5abe61b")

    def test_fractional_temperature_from_windows_driver(self):
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / "gpu.csv"
            file.write_text(f"2026/12/03 09:25:47, {GPU}, 15487, 16303, 99, 79.21, 287.71, 2902\n")
            self.assertEqual(gpu_samples(file), {"gpu_samples_count": 1, "peak_device_mib": 15487,
                                                 "peak_gpu_percent": 99, "max_gpu_C": 79.21})
