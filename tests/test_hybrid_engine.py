import base64
import hashlib
import hmac
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from runtime import hybrid_engine as engine


class HybridEngineTests(unittest.TestCase):
    def test_projector_proof_requires_recognized_backend_message_for_selected_gpu(self):
        for prefix in ("clip_ctx: CLIP using", "mtmd_backends: using"):
            for device in ("CPU", "CUDA1", "CUDA0"):
                with self.subTest(prefix=prefix, device=device):
                    line = f"{prefix} {device} backend\n"
                    gpu = engine.Evidence("CUDA0", engine.GPU)
                    gpu.observe(line)
                    self.assertEqual(engine.projector_backend(line), device)
                    self.assertEqual(gpu.projector_cuda.is_set(), device == "CUDA0")
        for line in ("other: CLIP using CUDA0 backend", "clip_ctx: CLIP using CUDA0 backend failed"):
            self.assertIsNone(engine.projector_backend(line))

    def test_listener_belongs_to_child_only_and_is_ipv4_loopback(self):
        with TemporaryDirectory() as temp:
            proc = Path(temp)
            (proc / "fd").mkdir()
            (proc / "fd/3").touch()
            (proc / "net").mkdir()
            table = proc / "net/tcp"
            loopback = f"0100007F:{engine.MODEL_PORT:04X}"
            def row(addr, inode):
                return f"0: {addr} 00000000:0000 0A 0 0 0 0 0 {inode}\n"
            with patch.object(engine.os, "readlink", return_value="socket:[99]"):
                table.write_text("header\n" + row(loopback, 22) + row("00000000:0001", 99))
                self.assertFalse(engine.listener_at(proc))
                table.write_text("header\n" + row(loopback, 99))
                self.assertTrue(engine.listener_at(proc))
                (proc / "net/tcp6").write_text("header\n" + row("0" * 32 + ":1234", 99))
                self.assertFalse(engine.listener_at(proc))

    def test_reviewed_pairs_and_selection(self):
        default = engine.pins(engine.ALIAS)
        upstream = engine.pins(engine.ALIAS, True)
        self.assertNotEqual(default["model_sha256"], upstream["model_sha256"])
        self.assertEqual(engine.pins(engine.BASE)["model_sha256"], engine.pins(engine.LORA)["model_sha256"])
        self.assertIsNone(engine.pins(engine.BASE)["adapter_sha256"])
        self.assertIsNotNone(engine.pins(engine.LORA)["adapter_sha256"])
        self.assertIsNotNone(engine.pins(engine.VISION)["projector_sha256"])
        with self.assertRaises(ValueError):
            engine.pins(engine.LORA, True)
        with self.assertRaises(ValueError):
            engine.artifacts("../outside")

    def test_session_key_and_signed_challenge(self):
        sample = {"alias": engine.VISION, "version": 1, "run_id": "a" * 32, "secret": "01" * 32}
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "session.json"
            path.write_text(json.dumps(sample))
            self.assertEqual(engine.session_file(path), sample)
            path.write_text(json.dumps(sample | {"version": True}))
            with self.assertRaises(ValueError):
                engine.session_file(path)
        expected = hmac.new(bytes.fromhex(sample["secret"]), b'{"alias":"vision","challenge":"abc"}', hashlib.sha256)
        self.assertEqual(engine.signature({"challenge": "abc", "alias": "vision"}, sample["secret"]), expected.hexdigest())
        self.assertNotEqual(engine.signature({"alias": "vision", "challenge": "d"}, sample["secret"]), expected.hexdigest())

    def test_required_flags_never_downgrade_or_use_a_prefix(self):
        common = "--model --alias --host --port --device --n-gpu-layers --ctx-size --parallel --fit --jinja --offline --no-agent --no-webui --verbosity"
        files = [Path("base.gguf"), Path("second.gguf")]
        for alias, flag in [(engine.LORA, "--lora"), (engine.VISION, "--mmproj")]:
            with self.subTest(alias=alias):
                with self.assertRaisesRegex(ValueError, flag):
                    engine.arguments(common + " " + flag + "-other", Path("engine"), alias, files)
                args, context = engine.arguments(common + " " + flag, Path("engine"), alias, files)
                self.assertEqual(args[args.index(flag) + 1], "second.gguf")
                self.assertEqual(args[args.index("--host") + 1], "127.0.0.1")
                self.assertEqual(context, 512 if alias == engine.LORA else 4096)

    def test_bad_artifact_refuses_before_server_start(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "one.gguf").write_bytes(b"GGUFdamaged")
            with patch.object(engine, "artifacts", return_value=[("one.gguf", "f" * 64)]):
                with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                    engine.verify_models(path, engine.ALIAS, False)

    def test_vision_probes_require_two_distinct_images_and_correct_answers(self):
        images = []
        def infer(port, path, *, timeout, payload):
            content = payload["messages"][0]["content"]
            raw = base64.b64decode(content[1]["image_url"]["url"].split(",", 1)[1])
            self.assertTrue(raw.startswith(b"\x89PNG"))
            images.append(raw)
            color = "blue" if len(images) == 1 else "red"
            return {"model": engine.VISION, "choices": [{"finish_reason": "stop", "message": {"content": color}}]}
        with patch.object(engine, "request_json", side_effect=infer):
            engine.probe_completion(engine.VISION)
        self.assertEqual(len(set(images)), 2)
        with patch.object(engine, "request_json", return_value={
                "model": engine.VISION, "choices": [{"finish_reason": "stop", "message": {"content": "red or blue"}}]}):
            with self.assertRaisesRegex(RuntimeError, "completion control"):
                engine.probe_completion(engine.VISION)
