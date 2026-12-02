import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from cuda_qualification import qualification_report


class QualificationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.reports = Path(temp.name).resolve()
        self.log = self.reports / "sample.txt"
        self.log.write_bytes(b"Result = PASS")
        self.proof = {"path": self.log.name, "sha256": hashlib.sha256(self.log.read_bytes()).hexdigest()}
        self.row = {"name": "deviceQuery", "toolkit": "sample", "status": "passed",
                    "finding": "Synthetic fixture", "evidence": [self.proof]}

    def recorded(self):
        index = {"schema_version": 1, "recorded_on": "2026-12-02", "machine": "fixture",
                 "gpu": "test", "driver": "test", "checks": [self.row]}
        (self.reports / "cuda-qualification.json").write_text(json.dumps(index), encoding="utf-8")
        return qualification_report(self.reports)["checks"][0]

    def test_missing_index_and_drift(self):
        self.assertEqual(qualification_report(self.reports)["report_status"], "unavailable")
        self.assertEqual(self.recorded()["evidence"][0]["url"], self.log.as_uri())
        self.log.write_bytes(b"changed")
        self.assertEqual(self.recorded()["status"], "unverified")
        self.log.unlink()
        self.assertEqual(self.recorded()["status"], "unverified")

    def test_only_evidence_within_reports_is_eligible(self):
        self.proof["path"] = "../sample.txt"
        result = self.recorded()
        self.assertEqual(result["status"], "unverified")
        self.assertNotIn("url", result["evidence"][0])

    def test_unexecuted_check_needs_no_receipt(self):
        self.row.update(status="not_run", evidence=[])
        self.assertEqual(self.recorded()["status"], "not_run")
        self.row["status"] = "passed"
        self.assertEqual(self.recorded()["status"], "unverified")


if __name__ == "__main__":
    unittest.main()
