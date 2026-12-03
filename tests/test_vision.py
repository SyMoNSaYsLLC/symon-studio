import base64
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import httpx
from fastapi.testclient import TestClient

from runtime.profiles import get_profile
from runtime.gpu import Evidence, GPU
from studio_app.api import create_app
from studio_app.images import missing_decoder
from studio_app.store import Store


class VisionChat(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.store = Store(Path(tmp) / "db.sqlite")
        self.profile = get_profile("symon-vision-1.0")

    def client(self, profile):
        app = create_app(Mock(poll=Mock(return_value=None)), {}, store=self.store, profile=profile)
        return TestClient(app, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 12345))

    def test_text_profile_rejects_attachments(self):
        with self.client(get_profile()) as client:
            self.assertEqual(client.post("/api/chat", json={"prompt": "inspect", "image": "YQ=="}).status_code, 422)

    def test_projector_cuda_proof_is_separate_from_language_buffers(self):
        gpu = Evidence("CUDA0", GPU)
        gpu.observe("mtmd_backends: using CPU backend")
        self.assertFalse(gpu.projector_cuda.is_set())
        gpu.observe("mtmd_backends: using CUDA0 backend")
        gpu.observe("sched_reserve: CUDA0 compute buffer size = 26.51 MiB")
        gpu.observe("mtmd_context: CUDA0 compute buffer size = 21.00 MiB")
        self.assertTrue(gpu.projector_cuda.is_set())
        self.assertEqual(gpu.cuda_buffers, {"compute": 26.51, "projector_compute": 21.0})

    @unittest.skipIf(missing_decoder(), "Install the optional pinned Windows image decoder")
    def test_vision_accepts_only_bounded_local_image_bytes(self):
        from PIL import Image
        invalid = ["file:///C:/secret.png", "https://example.invalid/img", {}, None, "YQ=="]
        buf = BytesIO()
        Image.new("RGB", (2049, 1)).save(buf, format="PNG")
        invalid.append(base64.b64encode(buf.getvalue()).decode("ascii"))
        with self.client(self.profile) as client:
            for image in invalid:
                with self.subTest(kind=type(image)):
                    self.assertEqual(client.post("/api/chat", json={"prompt":"inspect","image": image}).status_code, 422)

    @unittest.skipIf(missing_decoder(), "Install the optional pinned Windows image decoder")
    def test_inference_gets_pixels_and_saved_chat_keeps_only_text(self):
        from PIL import Image
        source = BytesIO()
        Image.new("RGB", (772, 386), "green").save(source, format="JPEG")
        encoded = base64.b64encode(source.getvalue()).decode("ascii")
        requests = []
        def inference(req):
            requests.append(json.loads(req.content))
            data = {"choices": [{"delta": {"content": "Green."}, "finish_reason":"stop"}]}
            return httpx.Response(200, text="data: " + json.dumps(data) + "\n\ndata: [DONE]\n\n")
        backend = httpx.AsyncClient(transport=httpx.MockTransport(inference))
        with self.client(self.profile) as client, patch("studio_app.chat.httpx.AsyncClient", return_value=backend):
            self.assertTrue(client.get("/health").json()["accepts_image"])
            result = client.post("/api/chat", json={"prompt": "Which color?", "image": encoded})
            done = json.loads(result.text.splitlines()[-1])
            self.assertEqual(done["kind"], "done")
            parts = requests[0]["messages"][-1]["content"]
            self.assertEqual(parts[1], {"type":"text","text":"Which color?"})
            inline = parts[0]["image_url"]["url"]
            self.assertTrue(inline.startswith("data:image/png;base64,"))
            with Image.open(BytesIO(base64.b64decode(inline.split(",", 1)[1]))) as img:
                self.assertEqual(img.size, (512, 256))
            saved = self.store.turns(done["chat"])[0][0]
            self.assertIn("Attached image", saved[0]["content"])
            self.assertNotIn("base64", json.dumps(saved))
