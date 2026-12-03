"""An explicit download must preserve prior files and publish only the reviewed bytes."""
from contextlib import redirect_stdout
from dataclasses import replace
import hashlib
from io import StringIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from runtime.profiles import Artifact, get_profile
from scripts.models import download_profile


class ProfileDownloadTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = b"GGUFdemo"
        artifact = Artifact("candidate.gguf", hashlib.sha256(self.data).hexdigest(), len(self.data))
        self.profile = replace(get_profile("uncensored_symon-1.0"), artifacts=(artifact,))
        self.enterContext(patch.dict(os.environ, SYMON_MODEL_DIR=str(self.root)))
        self.enterContext(patch.object(download_profile, "get_profile", return_value=self.profile))
        self.path = self.root / artifact.path
        self.enterContext(redirect_stdout(StringIO()))

    def test_pin_controls_download_and_verified_file_is_reused(self):
        def download(args, *, stdout, check):
            self.assertTrue(check)
            self.assertEqual(args[-1], f"https://huggingface.co/{self.profile.source}/resolve/{self.profile.revision}/candidate.gguf")
            stdout.write(self.data)
        with patch.object(download_profile.subprocess, "run", side_effect=download) as curl:
            download_profile.acquire(self.profile.id)
            download_profile.acquire(self.profile.id)
        self.assertEqual(curl.call_count, 1)
        self.assertEqual(self.path.read_bytes(), self.data)

    def test_wrong_digest_is_never_published_or_overwritten(self):
        def corrupt(args, *, stdout, check):
            stdout.write(b"badbytes")
        partial = self.path.with_suffix(".gguf.part")
        with patch.object(download_profile.subprocess, "run", side_effect=corrupt) as curl:
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                download_profile.acquire(self.profile.id)
            self.assertFalse(self.path.exists())
            self.assertEqual(partial.read_bytes(), b"badbytes")
            with self.assertRaises(FileExistsError):
                download_profile.acquire(self.profile.id)
            self.path.write_bytes(b"badbytes")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                download_profile.acquire(self.profile.id)
            self.assertEqual(curl.call_count, 1)
        self.assertEqual(self.path.read_bytes(), b"badbytes")
