from types import SimpleNamespace
import unittest

import httpx

from runtime.config import MODEL_API
from runtime.vllm_studio import VLLM_VERSION, check_protocol, cuda_allocation, listener_owner


class VllmLab(unittest.TestCase):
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
