from contextlib import nullcontext
from dataclasses import replace
import hashlib
import os
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest.mock import Mock, patch

from runtime import config, profiles
from runtime.gpu import LaunchError


class ModelProfiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for key in ("SYMON_MODEL_DIR", "SYMON_MODEL_FILE"):
            previous = os.environ.pop(key, None)
            if previous is None:
                self.addCleanup(os.environ.pop, key, None)
            else:
                self.addCleanup(os.environ.__setitem__, key, previous)
        os.environ["SYMON_MODEL_DIR"] = str(self.root)

    def test_default_20b_and_explicit_branded_override(self):
        profile = profiles.get_profile()
        self.assertEqual(profile.id, config.ALIAS)
        self.assertEqual(profile.context, 4096)
        self.assertEqual(profiles.artifact_paths(profile), (self.root / config.MODEL_NAME,))
        self.assertEqual(profile.artifacts[0].sha256, config.MODEL_SHA)
        self.assertEqual(profile.branded.sha256, config.BRANDED_MODEL_SHA)
        branded = self.root / config.BRANDED_MODEL_NAME
        os.environ["SYMON_MODEL_FILE"] = str(branded)
        self.assertEqual(profiles.artifact_paths(profile), (branded,))
        dolphin = profiles.get_profile("uncensored_symon-1.0")
        self.assertEqual(profiles.artifact_paths(dolphin), (self.root / dolphin.artifacts[0].path,))

    def test_unknown_disabled_and_missing_profiles(self):
        with self.assertRaisesRegex(ValueError, "Unknown Studio profile"):
            profiles.get_profile("arbitrary")
        sigils = profiles.get_profile("symon-sigils-1.0")
        self.assertIn("SVG", profiles.availability(sigils))
        with self.assertRaisesRegex(ValueError, "SVG"):
            profiles.resolve_artifacts(sigils)
        coder = profiles.get_profile("uncensored_symon-coder-1.0")
        self.assertEqual(coder.tool_policy, "off")
        self.assertIn("Missing", profiles.availability(coder))

    def test_artifact_path_cannot_escape_or_point_into_git(self):
        for relative in ("../other.gguf", "incoming/../../a.gguf", "/tmp/a", "K:/model.gguf",
                         "sub\\hidden.gguf", "a.gguf:stream"):
            with self.subTest(relative=relative), self.assertRaises(ValueError):
                config.checked_model_path(self.root, relative)
        (self.root / ".git").mkdir()
        with self.assertRaisesRegex(ValueError, "outside Git"):
            config.checked_model_path(self.root, "model.gguf")

    def test_managed_artifacts_must_be_ignored_and_untracked(self):
        (self.root / ".git").mkdir()
        models = self.root / "models"
        path = models / "fixture.gguf"
        with patch.object(config, "ROOT", self.root), patch.object(config.subprocess, "run") as git:
            git.return_value.returncode = 0
            self.assertEqual(config.checked_model_path(models, path.name), path)
            self.assertEqual(git.call_args.args[0], ["git", "-C", str(self.root), "check-ignore", "-q", "--", str(path)])
            git.return_value.returncode = 1
            with self.assertRaisesRegex(ValueError, "excluded from Git"):
                config.checked_model_path(models, path.name)

    def test_all_gguf_shards_must_match_before_launch(self):
        contents = b"GGUFsample"
        digest = hashlib.sha256(contents).hexdigest()
        artifacts = tuple(profiles.Artifact(f"weights/{n}.gguf", digest, len(contents)) for n in (1, 2))
        profile = replace(profiles.get_profile("qwen2.5-coder-7b-control"), artifacts=artifacts)
        first, second = profiles.artifact_paths(profile)
        first.parent.mkdir()
        first.write_bytes(contents)
        with self.assertRaisesRegex(ValueError, "2.gguf"):
            profiles.resolve_artifacts(profile)
        second.write_bytes(b"GGUFtamper")
        self.assertEqual(profiles.resolve_artifacts(profile, verify=False), (first, second))
        with self.assertRaisesRegex(LaunchError, "SHA-256"):
            profiles.resolve_artifacts(profile)
        second.write_bytes(contents)
        self.assertEqual(profiles.resolve_artifacts(profile), (first, second))

    def test_templates_are_local_pinned_and_specific_to_dolphin_chat(self):
        chat = profiles.get_profile("uncensored_symon-1.0")
        for item in profiles.list_profiles():
            if item != chat:
                self.assertIsNone(profiles.verified_chat_template(item))
        template = profiles.verified_chat_template(chat)
        self.assertEqual(template, profiles.TEMPLATE_ROOT / "dolphin-chatml-tools.jinja")
        for name in ("../template.jinja", "templates/../template.jinja", "D:/template.jinja", None):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Invalid chat template"):
                profiles.verified_chat_template(replace(chat, chat_template=name))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            profiles.verified_chat_template(replace(chat, chat_template_sha256="0" * 64))
        with patch.object(profiles, "TEMPLATE_ROOT", self.root), self.assertRaisesRegex(ValueError, "Missing"):
            profiles.verified_chat_template(chat)

    def test_image_hash_before_worker(self):
        data = b"fixture"
        pin = profiles.Artifact("incoming/test.safetensors", hashlib.sha256(data).hexdigest(), len(data))
        image = replace(profiles.get_profile(profiles.IMAGE_ID), artifacts=(pin,))
        path, = profiles.artifact_paths(image)
        path.parent.mkdir()
        path.write_bytes(b"altered")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            profiles.resolve_artifacts(image)

    @unittest.skipUnless(os.name == "nt", "Native Windows GPU launcher")
    def test_concurrent_native_profile_start_fails_before_model_load(self):
        from runtime import launch
        name = "Local\\SymonStudio-Test-" + uuid.uuid4().hex
        script = (
            "import sys\nfrom runtime import launch\nlaunch.PROFILE_MUTEX = sys.argv[1]\n"
            "try:\n    with launch.native_profile_lock(): pass\n"
            "except launch.LaunchError as exc: sys.exit(str(exc))"
        )
        with patch.object(launch, "PROFILE_MUTEX", name), launch.native_profile_lock():
            result = subprocess.run([sys.executable, "-B", "-c", script, name], cwd=config.ROOT,
                                    capture_output=True, text=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("already starting or running", result.stderr)
        with patch.object(launch, "PROFILE_MUTEX", name), launch.native_profile_lock():
            pass

    @unittest.skipUnless(os.name == "nt", "Native Windows GPU launcher")
    def test_launcher_passes_alias_context_and_probes_selected_model(self):
        from runtime import launch
        chosen = profiles.get_profile("uncensored_symon-1.0")
        binary = Mock()
        binary.pid = 1234
        binary.poll.return_value = None
        binary.stdout = []
        proof = Mock(cuda_buffers={"model": 100, "compute": 1, "kv": 2})
        proof.snapshot.return_value = (True, (33, 33))
        proof.missing_cuda_buffers.return_value = []
        listener = Mock(status=launch.psutil.CONN_LISTEN, laddr=(config.HOST, config.MODEL_PORT))
        with (patch.object(launch, "native_profile_lock", return_value=nullcontext()),
              patch.object(launch, "check_ports"), patch.object(launch, "resolve_artifacts", return_value=(self.root / "primary.gguf",)) as checked,
              patch.object(launch.subprocess, "run", return_value=Mock(stdout="CUDA0: NVIDIA GeForce RTX 5070 Ti", stderr="")),
              patch.object(launch.subprocess, "Popen", return_value=binary) as spawn,
              patch.object(launch, "supervise", return_value=None), patch.object(launch, "Evidence", return_value=proof),
              patch.object(launch.psutil, "Process") as ps, patch.object(launch, "ready", return_value=True),
              patch.object(launch, "has_model", return_value=True) as health):
            ps.return_value.net_connections.return_value = [listener]
            with launch.serving_model(chosen) as (child, evidence):
                self.assertIs(child, binary)
                self.assertEqual(evidence["context"], chosen.context)
            checked.assert_called_once_with(chosen)
            argv = spawn.call_args.args[0]
            self.assertEqual(argv[argv.index("--alias") + 1], chosen.id)
            self.assertEqual(argv[argv.index("--model") + 1], str(self.root / "primary.gguf"))
            self.assertEqual(argv[argv.index("--ctx-size") + 1], str(chosen.context))
            self.assertEqual(argv[argv.index("--chat-template-file") + 1], str(profiles.verified_chat_template(chosen)))
            self.assertIn("--jinja", argv)
            self.assertIn("--offline", argv)
            health.assert_called_once_with(config.MODEL_PORT, chosen.id)
            binary.terminate.assert_called_once()


if __name__ == "__main__":
    unittest.main()
