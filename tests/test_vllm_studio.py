from types import SimpleNamespace
import json
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx

from runtime.config import MODEL_API
from runtime.gpu import GPU
from runtime import vllm_wsl_probe as worker
from runtime.vllm_studio import VLLM_VERSION, check_protocol, confirmed_worker, cuda_allocation, listener_owner


class VllmLab(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "linux", "Linux Unix socket peer credentials")
    def test_private_unix_socket_checks_nonce_pid_uid_and_modes(self):
        nonce = "c" * 32
        with TemporaryDirectory() as home, patch.object(Path, "home", return_value=Path(home)):
            path, close = worker.publish_worker(lambda: {"allocated_bytes": 77})
            self.addCleanup(close)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with socket.socket(socket.AF_UNIX) as client:
                client.settimeout(2)
                client.connect(str(path))
                self.assertEqual(worker.peer(client)[:2], (os.getpid(), os.geteuid()))
                client.sendall(nonce.encode() + b"\n")
                with client.makefile("rb") as stream:
                    reply = json.loads(stream.readline(4096))
            self.assertEqual(reply, {"challenge": nonce, "worker_pid": os.getpid(), "allocated_bytes": 77})
            path.parent.chmod(0o755)
            with self.assertRaisesRegex(ValueError, "private"):
                worker.state_dir()

    def test_wsl_proof_requires_challenge_identity_and_attributable_memory(self):
        nonce = "a" * 32
        observed = {"challenge": nonce, "runtime_version": VLLM_VERSION, "device": GPU,
                    "model_sha256": worker.BASE_SHA, "adapter_sha256": worker.ADAPTER_SHA,
                    "allocated_bytes": 2**30, "api_pid": 100, "worker_pid": 102,
                    "api_start": 364, "worker_start": 422}
        self.assertEqual(confirmed_worker(observed, nonce)["allocated_mib"], 1024)
        for field, other in (("challenge", "old"), ("allocated_bytes", "[N/A]"),
                             ("allocated_bytes", True), ("worker_pid", 0),
                             ("runtime_version", "different"), ("model_sha256", "unverified"),
                             ("adapter_sha256", "unverified"), ("device", "cpu")):
            with self.subTest(field=field, other=other), self.assertRaises(ValueError):
                confirmed_worker(observed | {field: other}, nonce)

    def test_worker_must_descend_from_local_listener_in_the_same_cgroup(self):
        rows = {100: (9, 364, "/lab"), 101: (100, 401, "/lab"), 102: (101, 422, "/lab")}
        with patch.object(worker, "proc_identity", side_effect=rows.__getitem__):
            self.assertEqual(worker.lineage(102, 100), (364, 422))
            rows[101] = (1, 401, "/lab")
            with self.assertRaisesRegex(ValueError, "descend"):
                worker.lineage(102, 100)
            rows[101] = (100, 401, "/other")
            with self.assertRaisesRegex(ValueError, "cgroup"):
                worker.lineage(102, 100)

    def test_only_loopback_owner_and_related_cuda_allocations_count(self):
        def listener(ip, pid):
            return SimpleNamespace(status="LISTEN", laddr=SimpleNamespace(ip=ip, port=8091), pid=pid)
        self.assertEqual(listener_owner([listener("127.0.0.1", 12)]), 12)
        for invalid in ([], [listener("0.0.0.0", 12)], [listener("127.0.0.1", None)]):
            with self.assertRaises(ValueError):
                listener_owner(invalid)
        devices = "GPU-uuid, NVIDIA RTX"
        rows = "12, GPU-uuid, 30\n14, GPU-uuid, 100\n40, GPU-uuid, 600"
        self.assertEqual(cuda_allocation({12, 14}, rows, devices)["allocated_mib"], 130)
        with self.assertRaises(ValueError):
            cuda_allocation({30}, rows, devices)

    def test_protocol_requires_pinned_version_advertised_alias_and_completion(self):
        alias = "symon-lora-lab"
        responses = {"/version": {"version": VLLM_VERSION}, "/v1/models": {"data": [{"id": alias}]},
                     "/v1/chat/completions": {"model": alias, "choices": [{"message": {"content": "Hello"}}]}}
        def respond(req):
            return httpx.Response(200, json=responses[req.url.path])
        with httpx.Client(base_url=MODEL_API, transport=httpx.MockTransport(respond)) as client:
            check_protocol(client, alias)
            with self.assertRaisesRegex(ValueError, "advertise"):
                check_protocol(client, "missing")
            responses["/v1/chat/completions"]["model"] = "wrong"
            with self.assertRaisesRegex(ValueError, "selected alias"):
                check_protocol(client, alias)
            responses["/version"]["version"] = "wrong"
            with self.assertRaisesRegex(ValueError, "Expected vLLM"):
                check_protocol(client, alias)
