"""Offline Windows-host contract checks. All inference, relay and WSL identities below are fixtures."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import httpx
from fastapi.testclient import TestClient
import psutil

from runtime import hybrid_engine as engine, hybrid_studio as host
from runtime.config import ALIAS
from runtime.gpu import GPU


def session(alias=ALIAS):
    return {"version": 1, "alias": alias, "run_id": "a" * 32, "secret": "b" * 64}


def signed(s, challenge, **override):
    alias = s["alias"]
    n = 33 if alias == engine.VISION else 25
    proof = {"version": 1, "alias": alias, "os": "linux", "backend": engine.ENGINE, "model_port": 18091,
             "runtime_sha256": engine.BINARY_SHA, "run_id": s["run_id"], "challenge": challenge, "device": GPU,
             "model_path": "/mnt/s/models/test.gguf", "layers": [n, n], "buffers_mib": {"kv": 1, "model": 2,
             "compute": 3}, "pid": 123, "completion_verified": True, "gpu_ok": True, **engine.pins(alias),
             "context": 512 if alias in (engine.LORA, engine.BASE) else 4096}
    if alias == engine.VISION:
        proof["projector_device"] = "CUDA0"
    if alias in (engine.LORA, engine.BASE):
        proof["adapter_loaded"] = alias == engine.LORA
    proof.update(override)
    return {**proof, "signature": engine.signature(proof, s["secret"])}


class HostContract(unittest.TestCase):
    def test_prepare_fresh_run_and_isolate_descriptor(self):
        with TemporaryDirectory() as tmp, patch.object(host, "unused") as ports:
            root = Path(tmp).resolve() / "hybrid-runs"
            path = root / "one"
            host.prepare(path, ALIAS, root)
            self.assertEqual([c.args[0] for c in ports.call_args_list], [18765, 18091, 18092])
            data = engine.session_file(path / "session.json")
            self.assertEqual(data["alias"], ALIAS)
            with self.assertRaises(FileExistsError):
                host.prepare(path, ALIAS, root)
            with self.assertRaises(ValueError):
                host.prepare(root.parent / "outside", ALIAS, root)
            self.assertEqual(data, engine.session_file(path / "session.json"))

    def test_tuning_is_opt_in_and_attested(self):
        with TemporaryDirectory() as tmp, patch.object(host, "unused"):
            root = Path(tmp).resolve()
            path = root / "tuned"
            host.prepare(path, ALIAS, root, context=131072, ubatch=1024)
            s = engine.session_file(path / "session.json")
            self.assertEqual((s["version"], s["context"], s["ubatch"]), (2, 131072, 1024))
            with self.assertRaises(ValueError):
                host.prepare(root / "wrong", engine.VISION, root, context=4096)
            nonce = "d"*32
            fields = {"version": 2, "context": 131072, "slots": 1, "batch": 2048, "ubatch": 1024,
                      "kv_banks_mib": [15.0, 3.0], "cpu_kv_mib": 0.0,
                      "buffers_mib": {"model": 20.0, "kv": 18.0, "compute": 6.0}}
            self.assertEqual(host.verify(signed(s, nonce, **fields), s, nonce, False)["context"], 131072)
            for bad in ({"context": 4096}, {"version": 1}, {"slots": 2}, {"slots": True}, {"ubatch": 512},
                        {"kv_banks_mib": [15.0]}, {"cpu_kv_mib": .25}, {"kv_banks_mib": [True, 17.0]}):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    host.verify(signed(s, nonce, **(fields | bad)), s, nonce, False)

    def test_reject_foreign_distro_or_unrelated_loopback_server(self):
        with patch.object(host, "distro_output", return_value="other\n") as cli:
            with self.assertRaisesRegex(ValueError, "Start the selected"):
                host.check_distro("SymonStudioLab", "0" * 32, {})
            self.assertEqual(cli.call_count, 1)
        with patch.object(host, "distro_output", side_effect=["SymonStudioLab", '{"other":1}']):
            with self.assertRaisesRegex(ValueError, "different"):
                host.check_distro("SymonStudioLab", "0" * 32, {})
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {"ProgramFiles": tmp, "SystemRoot": tmp}):
            current = Path(tmp)
            relay = current / "WSL" / "wslrelay.exe"
            self.assertTrue(host.relay_path(relay))
            self.assertFalse(host.relay_path(current / "fake" / "wslrelay.exe"))
            for ip, exe, expected in [(host.HOST, relay, True), (host.HOST, current / "python.exe", False),
                                      ("0.0.0.0", relay, False)]:
                rows = [SimpleNamespace(laddr=SimpleNamespace(ip=ip, port=p), status="LISTEN", pid=99)
                        for p in (18091, 18092)]
                with patch.object(psutil, "net_connections", return_value=rows), patch.object(
                        psutil, "Process", return_value=Mock(exe=Mock(return_value=str(exe)))):
                    if expected:
                        host.check_relays()
                    else:
                        with self.assertRaises(ValueError):
                            host.check_relays()

    def test_signed_proof_requires_pins_fresh_nonce_and_cuda(self):
        challenge = "c" * 32
        for alias in engine.ALIASES:
            with self.subTest(alias=alias):
                s = session(alias)
                result = host.verify(signed(s, challenge), s, challenge, False)
                self.assertEqual(result["model_sha256"], engine.pins(alias)["model_sha256"])
                self.assertNotIn("secret", result)
                self.assertNotIn("signature", result)
        s = session()
        for override in [dict(runtime_sha256="0" * 64), dict(model_sha256="0" * 64), dict(device="CPU"),
                         dict(completion_verified=False), dict(layers=[24, 25]), dict(layers=[1, 1]),
                         dict(buffers_mib={"model": 12}), dict(os="windows"), dict(alias="foreign")]:
            with self.subTest(override=override), self.assertRaises(ValueError):
                host.verify(signed(s, challenge, **override), s, challenge, False)
        with self.assertRaises(ValueError):
            host.verify(signed(s, challenge), s, "d" * 32, False)
        with self.assertRaises(ValueError):
            host.verify(signed(s, challenge) | {"signature": "0" * 64}, s, challenge, False)
        with self.assertRaises(ValueError):
            host.verify(signed(s, challenge), s, challenge, True)
        with self.assertRaises(ValueError):
            host.verify(signed(session(engine.LORA), challenge, adapter_loaded=False), session(engine.LORA),
                        challenge, False)
        with self.assertRaises(ValueError):
            host.verify(signed(session(engine.VISION), challenge, projector_device="CPU"), session(engine.VISION),
                        challenge, False)

    def test_each_check_queries_new_nonce_and_refuses_replaced_process(self):
        s = session()
        process = host.WslEngine(s, False)
        challenges = []
        pid = 100
        def respond(port, path):
            if port == 18092:
                challenge = path.partition("=")[2]
                challenges.append(challenge)
                return signed(s, challenge, pid=pid)
            if path == "/props":
                return {"default_generation_settings": {"n_ctx": 4096}, "total_slots": 1}
            self.assertEqual((port, path), (18091, "/v1/models"))
            return {"data": [{"id": ALIAS}]}
        with patch.object(host, "request_json", side_effect=respond), patch.object(host, "check_relays"), patch.object(
                host, "check_distro") as distro:
            self.assertEqual(process.poll(), 1)
            process.check("SymonStudioLab")
            self.assertIsNone(process.poll())
            self.assertEqual(distro.call_count, 1)
            pid += 1
            self.assertEqual(process.poll(), 1)
            self.assertEqual(len(set(challenges)), 3)
        with patch.object(host, "check_relays", side_effect=ValueError("foreign listener")):
            self.assertEqual(process.poll(), 1)

    def test_attach_fixture_serves_separate_ui_and_model_urls(self):
        s = session()
        evidence = host.verify(signed(s, "0" * 32), s, "0" * 32, False)
        with TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / "run"
            path.mkdir()
            (path / "session.json").write_text(json.dumps(s), encoding="utf-8")
            verified = Mock(return_value=evidence)
            with patch.object(host, "RUNS", path.parent), patch.object(host, "unused"), patch.object(
                    host.WslEngine, "check", verified), patch("studio_app.server.serve") as serve, patch("builtins.print"):
                host.attach(path, "SymonStudioLab", False)
                self.assertEqual(serve.call_args.kwargs["port"], 18765)
                self.assertEqual(verified.call_args.args, ("SymonStudioLab",))
                app, = serve.call_args.args
                seen = []
                def response(request):
                    seen.append(str(request.url))
                    return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"fixture"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n')
                backend = httpx.AsyncClient(transport=httpx.MockTransport(response))
                with TestClient(app, base_url=host.ORIGIN, client=(host.HOST, 50000)) as http, patch(
                        "studio_app.chat.httpx.AsyncClient", return_value=backend):
                    self.assertEqual(http.get("/health").json()["gpu"], evidence)
                    self.assertEqual([p["id"] for p in http.get("/api/profiles").json()["profiles"]], [ALIAS])
                    self.assertEqual(http.post("/api/chat", headers={"origin": "http://127.0.0.1:8765"},
                                               json={"prompt": "fixture"}).status_code, 403)
                    reply = http.post("/api/chat", headers={"origin": host.ORIGIN}, json={"prompt": "fixture"})
                    self.assertEqual(json.loads(reply.text.splitlines()[-1])["kind"], "done")
                    self.assertEqual(seen, ["http://127.0.0.1:18091/v1/chat/completions"])
                    verified.side_effect = ValueError("engine closed")
                    self.assertEqual(http.get("/health").status_code, 503)
                    self.assertEqual(http.post("/api/chat", json={"prompt": "fixture"}).status_code, 503)
                    self.assertEqual(len(seen), 1)
