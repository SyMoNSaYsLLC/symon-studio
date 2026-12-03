"""Local Studio image generation through the reviewed CUDA sd-cli build."""
from __future__ import annotations

import asyncio
import base64
import hashlib
from io import BytesIO
import os
from pathlib import Path
import re
import secrets
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse

from runtime.config import HOME, ROOT
from runtime.profiles import IMAGE_ID, get_profile


RUNTIME = ROOT / "build" / "image-runtime-cuda" / "bin" / "sd-cli.exe"
CUDA_BIN = ROOT / "envs" / "cuda-13.5" / "Library" / "bin"
IMAGE_PROFILE = get_profile(IMAGE_ID)
CHECKPOINT = ROOT / "models" / IMAGE_PROFILE.artifacts[0].path
CHECKPOINT_SHA = IMAGE_PROFILE.artifacts[0].sha256
CHECKPOINT_BYTES = IMAGE_PROFILE.artifacts[0].bytes
MODEL = IMAGE_PROFILE.source
MODEL_REV = IMAGE_PROFILE.revision
RUNTIME_REV = "f93d45bb33bccf15ccfd8df63202b63431c7dc83"
BACKEND = "stable-diffusion.cpp f93d45b / CUDA"
STEPS = 16
MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_BODY_BYTES = 4 * ((MAX_IMAGE_BYTES + 2) // 3) + 8192
MAX_EDGE = 2048


def missing_decoder():
    try:
        import PIL
        if PIL.__version__ == "13.0.0":
            return None
    except ImportError:
        pass
    return "Install the pinned image decoder from requirements-images-windows.txt."


def decode_input(encoded):
    """Decode one bounded inline PNG/JPEG and strip metadata for local inference."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    if not isinstance(encoded, str) or len(encoded) > 4 * ((MAX_IMAGE_BYTES + 2) // 3):
        raise HTTPException(422, "Select a PNG or JPEG under 4 MiB.")
    try:
        raw = base64.b64decode(encoded, validate=True)
        if not 0 < len(raw) <= MAX_IMAGE_BYTES:
            raise ValueError
        with Image.open(BytesIO(raw), formats=("PNG", "JPEG")) as image:
            if max(image.size) > MAX_EDGE or getattr(image, "n_frames", 1) != 1:
                raise ValueError
            image.load()
            normalized = ImageOps.exif_transpose(image).convert("RGB")
            normalized.info.clear()
            return normalized
    except (ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError):
        raise HTTPException(422, "Select a single valid PNG or JPEG under 4 MiB and 2048 pixels per side.") from None


def vision_image_url(encoded):
    from PIL import Image

    image = decode_input(encoded)
    image.thumbnail((512, 512), Image.Resampling.LANCZOS)
    with BytesIO() as output:
        image.save(output, format="PNG")
        return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode("ascii")


def image_options(data):
    allowed = {"prompt", "mode", "size", "seed", "strength", "image"}
    if data.keys() - allowed:
        raise HTTPException(422, "Unknown image generation option.")
    mode, prompt = data.get("mode"), data.get("prompt")
    size, seed, strength = data.get("size", 512), data.get("seed"), data.get("strength", 0.65)
    if mode not in ("text-to-image", "image-to-image"):
        raise HTTPException(422, "Choose text-to-image or image-to-image.")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 1200 or "\x00" in prompt:
        raise HTTPException(422, "Enter a prompt of up to 1200 characters.")
    try:
        prompt.encode("utf-8")
    except UnicodeError:
        raise HTTPException(422, "Use valid UTF-8 in the prompt.") from None
    if type(size) is not int or size not in (512, 768, 1024):
        raise HTTPException(422, "Choose a square size of 512, 768 or 1024 pixels.")
    if seed is not None and (type(seed) is not int or not 0 <= seed < 2**32):
        raise HTTPException(422, "Use a seed between 0 and 4294967295.")
    if mode == "text-to-image" and "image" in data:
        raise HTTPException(422, "An input image is accepted only in image-to-image mode.")
    if mode == "image-to-image" and (type(strength) not in (int, float) or not 0.1 <= strength <= 0.95):
        raise HTTPException(422, "Choose image strength between 0.1 and 0.95.")
    return mode, prompt.strip(), size, secrets.randbits(32) if seed is None else seed, strength


class ImageRuntime:
    def __init__(self, checkpoint=None):
        self.checkpoint = Path(checkpoint) if checkpoint is not None else CHECKPOINT
        self.output = HOME / "data" / "images"
        self._job = asyncio.Lock()
        self._verified_model = None

    def missing(self):
        if not RUNTIME.is_file() or not CUDA_BIN.is_dir():
            return "The pinned CUDA image runtime is missing. Follow the Studio image setup guide."
        if not self.checkpoint.is_file() or self.checkpoint.stat().st_size != CHECKPOINT_BYTES:
            return f"Place the pinned {self.checkpoint.name} in the configured image model directory."
        return missing_decoder()

    def status(self):
        detail = self.missing()
        return {"enabled": True, "ready": detail is None, "busy": self._job.locked(),
                "model": MODEL, "profile": IMAGE_ID, "backend": BACKEND, "detail": detail}

    def _verify_checkpoint(self):
        info = self.checkpoint.stat()
        identity = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
        if identity == self._verified_model:
            return
        if self.checkpoint.resolve() != self.checkpoint or info.st_size != CHECKPOINT_BYTES:
            raise HTTPException(503, "The pinned image checkpoint must be a regular local file at the verified profile path.")
        with self.checkpoint.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        if digest != CHECKPOINT_SHA:
            raise HTTPException(503, "The image checkpoint failed its pinned SHA-256 check.")
        self._verified_model = identity

    async def _run(self, *args, cwd, timeout):
        env = os.environ.copy()
        env["PATH"] = str(CUDA_BIN) + os.pathsep + env.get("PATH", "")
        try:
            proc = await asyncio.create_subprocess_exec(str(RUNTIME), *args, cwd=cwd, env=env,
                                                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                                       stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        except OSError:
            raise HTTPException(503, "The pinned Windows CUDA image runtime could not start.") from None
        try:
            output, _ = await asyncio.wait_for(proc.communicate(), timeout)
        except (asyncio.CancelledError, TimeoutError) as exc:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()
            if isinstance(exc, asyncio.CancelledError):
                raise
            raise HTTPException(504, "Image generation timed out.") from None
        return proc.returncode, output.decode("utf-8", "replace")

    async def generate(self, data):
        mode, prompt, size, seed, strength = image_options(data)
        if detail := self.missing():
            raise HTTPException(503, detail)
        if self._job.locked():
            raise HTTPException(409, "An image is already generating.")
        async with self._job:
            image = decode_input(data.get("image")) if mode == "image-to-image" else None
            self.output.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix="symon-image-", dir=self.output) as work:
                work = Path(work)
                version_status, version = await self._run("--version", cwd=work, timeout=20)
                if version_status or RUNTIME_REV not in version:
                    raise HTTPException(503, "The image runtime revision does not match the pinned CUDA build.")
                device_status, devices = await self._run("--list-devices", cwd=work, timeout=20)
                gpu = re.search(r"^[ \t]*CUDA0\t([^\r\n]+)", devices, re.IGNORECASE | re.MULTILINE)
                if device_status or not gpu:
                    raise HTTPException(503, "CUDA0 is unavailable. Image generation requires an NVIDIA CUDA device.")
                await asyncio.to_thread(self._verify_checkpoint)
                render = work / "render.png"
                prompt_file = work / "prompt.txt"
                prompt_file.write_text(prompt, encoding="utf-8")
                args = ["--backend", "cuda0", "--params-backend", "cuda0", "--auto-fit", "off",
                        "--model", str(self.checkpoint), "--width", str(size), "--height", str(size),
                        "--prompt-file", str(prompt_file), "--steps", str(STEPS), "--seed", str(seed), "--output", str(render),
                        "--verbose"]
                if image is not None:
                    source = work / "input.png"
                    image.save(source)
                    args += ["--init-img", str(source), "--strength", str(strength)]
                code, log = await self._run(*args, cwd=work, timeout=240)
                if code or not render.is_file():
                    message = ("The CUDA image job ran out of GPU memory. Close other GPU work or use a smaller size."
                               if re.search(r"out of memory|failed to allocate|cudaMalloc", log, re.I)
                               else "The CUDA image runtime failed to produce an image.")
                    raise HTTPException(503, message)
                from PIL import Image

                name = uuid4().hex + ".png"
                try:
                    with Image.open(render, formats=("PNG",)) as result:
                        if result.size != (size, size):
                            raise HTTPException(503, "The CUDA runtime returned an unexpected image size.")
                        result.load()
                        rgb = result.convert("RGB")
                        rgb.info.clear()
                        rgb.save(work / name)
                except OSError:
                    raise HTTPException(503, "The CUDA runtime returned an unreadable image.") from None
                (work / name).replace(self.output / name)
                return {"url": "/api/images/files/" + name, "mode": mode, "model": MODEL, "profile": IMAGE_ID, "backend": BACKEND,
                        "model_revision": MODEL_REV, "checkpoint_sha256": CHECKPOINT_SHA, "runtime_revision": RUNTIME_REV,
                        "device": gpu[1].strip(), "width": size, "height": size, "seed": seed, "steps": STEPS}


def attach_image_routes(app, images, read_body):
    @app.post("/api/images")
    async def generate(request: Request):
        return await images.generate(await read_body(request, max_bytes=MAX_BODY_BYTES))

    @app.get("/api/images/files/{name}")
    def output(name: str):
        file = images.output / name
        if not re.fullmatch(r"[0-9a-f]{32}\.png", name) or not file.is_file() or file.resolve() != file:
            raise HTTPException(404, "Image not found.")
        return FileResponse(file, media_type="image/png")
