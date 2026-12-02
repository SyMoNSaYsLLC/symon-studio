import base64
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from studio_app.api import create_app
from studio_app.images import RUNTIME_REV, ImageRuntime, decode_input, image_options
from studio_app.store import Store

try:
    from PIL import Image
except ImportError:
    Image = None


class ImagesTest(unittest.TestCase):
    def test_routes_are_opt_in_and_local(self):
        payload = {"mode": "text-to-image", "prompt": "A green circle", "seed": 0}
        client_options = {"base_url": "http://127.0.0.1:8765", "client": ("127.0.0.1", 59147)}
        with TemporaryDirectory() as temp:
            store = Store(Path(temp) / "studio.sqlite3")
            with TestClient(create_app(None, None, store=store), **client_options) as chat:
                self.assertEqual(chat.get("/api/images/status").json(), {"enabled": False})
                self.assertEqual(chat.post("/api/images", json=payload).status_code, 404)
            images = ImageRuntime()
            with (patch.object(images, "missing", return_value="Pinned runtime missing."),
                  TestClient(create_app(None, None, store=store, images=images), **client_options) as api):
                self.assertEqual(api.get("/health").json()["mode"], "images")
                self.assertEqual(api.get("/api/chats").json(), [])
                self.assertEqual(api.post("/api/chat", json={"prompt": "hi"}).status_code, 503)
                self.assertEqual(api.get("/api/images/status").json()["ready"], False)
                self.assertEqual(api.post("/api/images", json=payload).json(), {"detail": "Pinned runtime missing."})
                self.assertEqual(api.post("/api/images", json=payload,
                                          headers={"Origin": "https://example.invalid"}).status_code, 403)
                self.assertEqual(api.get("/api/images/files/user.txt").status_code, 404)

    def test_only_fixed_dimensions_and_inline_image_inputs(self):
        valid = {"mode": "text-to-image", "prompt": "  A green circle  ", "seed": 0}
        self.assertEqual(image_options(valid)[:4], ("text-to-image", "A green circle", 512, 0))
        for invalid in ({"path": "C:/image.png"}, {"image": "ignored"}, {"size": 1200}, {"seed": True},
                        {"prompt": "\ud800"}, {"prompt": "\0"}, {"seed": -1}, {"mode": "other"}):
            with self.subTest(fields=list(invalid)), self.assertRaises(HTTPException):
                image_options(valid | invalid)

    @unittest.skipIf(Image is None, "Optional image decoder is unavailable")
    def test_validated_image_is_normalized_to_rgb(self):
        def encode(image):
            with BytesIO() as raw:
                image.save(raw, format="PNG")
                return base64.b64encode(raw.getvalue()).decode("ascii")

        image = decode_input(encode(Image.new("RGBA", (16, 16), (20, 120, 90, 255))))
        self.assertEqual((image.mode, image.size, image.getpixel((0, 0))), ("RGB", (16, 16), (20, 120, 90)))
        for bad in ("not a PNG", "a" * (6 * 1024 * 1024), encode(Image.new("RGB", (2049, 2)))):
            with self.assertRaises(HTTPException) as error:
                decode_input(bad)
            self.assertEqual(error.exception.status_code, 422)

    @unittest.skipIf(Image is None, "Optional image decoder is unavailable")
    def test_jpeg_orientation_is_applied_before_dropping_metadata(self):
        photo = Image.new("RGB", (32, 16))
        photo.getexif()[274] = 6
        with BytesIO() as raw:
            photo.save(raw, format="JPEG", exif=photo.getexif())
            decoded = decode_input(base64.b64encode(raw.getvalue()).decode("ascii"))
        self.assertEqual(decoded.size, (16, 32))
        self.assertFalse(decoded.info)


class CudaRequiredTest(unittest.IsolatedAsyncioTestCase):
    async def test_cpu_only_runtime_is_refused_before_model_load(self):
        runtime = ImageRuntime()
        with TemporaryDirectory() as tmp:
            runtime.output = Path(tmp)
            with (patch.object(runtime, "missing", return_value=None),
                  patch.object(runtime, "_run", new_callable=AsyncMock, side_effect=[(0, RUNTIME_REV), (0, "CPU\tHost processor\n")]),
                  patch.object(runtime, "_verify_checkpoint") as load):
                with self.assertRaises(HTTPException) as failure:
                    await runtime.generate({"mode": "text-to-image", "prompt": "A green circle"})
                self.assertEqual(failure.exception.status_code, 503)
                self.assertIn("CUDA0 is unavailable", failure.exception.detail)
                load.assert_not_called()
