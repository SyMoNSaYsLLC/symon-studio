"""Studio's loopback FastAPI boundary from the original bundle, extended for the web client."""
import asyncio
import json
from pathlib import Path
import sys
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import ClientDisconnect
from starlette.staticfiles import StaticFiles

from services.connectors.client import LOCAL_NO_AUTH_MCP, ConnectorError, Connectors, Vault, endpoint
from services.connectors.stdio import PREFIX as STDIO_PREFIX, programs
from runtime.config import ALIAS, CONTEXT_20B, HOST, MODEL_API, ROOT, STUDIO_URL
from runtime.profiles import IMAGE_ID, availability, get_profile, list_profiles, resolve_artifacts
from .chat import allowed_tools, generate
from .store import Store

MAX_JSON_BYTES = 32 * 1024


async def read_body(request, *, max_bytes=MAX_JSON_BYTES):
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        raise HTTPException(415, "Use application/json.")
    body = bytearray()
    try:
        async with asyncio.timeout(10):
            async for chunk in request.stream():
                if len(body) + len(chunk) > max_bytes:
                    raise HTTPException(413, "Request body is too large.")
                body.extend(chunk)
        data = json.loads(body)
        if not isinstance(data, dict):
            raise ValueError
        return data
    except (ValueError, UnicodeError, ClientDisconnect):
        raise HTTPException(400, "Invalid JSON request.") from None
    except TimeoutError:
        raise HTTPException(408, "Request body timed out.") from None


def create_app(process, evidence, *, store=None, images=None, profile=None, studio_url=STUDIO_URL,
               model_api=MODEL_API, check_backend=None):
    profile = profile or get_profile(IMAGE_ID if images is not None else ALIAS)
    prompt_bytes = 8192
    chat_body_bytes = MAX_JSON_BYTES
    if profile.id == ALIAS and (profile.context or 0) > CONTEXT_20B[0]:
        # This bounds request memory. The model tokenizer determines the actual context cost.
        prompt_bytes = 4 * min(profile.context, CONTEXT_20B[-1])
        chat_body_bytes += 6 * prompt_bytes  # JSON can escape one input byte as six ASCII bytes.
    app = FastAPI(title="Symon Studio", openapi_url=None, docs_url=None, redoc_url=None)
    store = store or Store()
    links = Connectors(store, studio_url=studio_url)
    generating = False
    for row in store.connectors():
        if row["status"] in {"Discovering", "Sign-in required"}:
            store.status(row["id"], "Discovery interrupted. Select Discover tools.")

    @app.middleware("http")
    async def local_request_only(request: Request, call_next):
        local = request.client and request.client.host == HOST
        origin = request.headers.get("origin")
        if not local or (origin is not None and origin != studio_url):
            return JSONResponse({"detail": "Local Studio requests only."}, status_code=403)
        response = await call_next(request)
        response.headers.update({"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                                 "X-Content-Type-Options": "nosniff",
                                 "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; "
                                                            "object-src 'none'; base-uri 'none'; form-action 'self'"})
        return response

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST], www_redirect=False)

    @app.get("/")
    def index():
        return FileResponse(ROOT / "web" / "index.html")

    @app.get("/health")
    def health():
        if process is None and images is not None:
            return {"status": "ready", "mode": "images", "profile": profile.id, "model": None,
                    "tool_policy": profile.tool_policy, "gpu": None}
        alive = process is not None and process.poll() is None
        return JSONResponse({"status": "ready" if alive else "offline", "model": profile.id, "profile": profile.id,
                             "tool_policy": profile.tool_policy, "accepts_image": profile.accepts_image,
                             "gpu": evidence if alive else None}, status_code=200 if alive else 503)

    @app.get("/v1/models")
    def models():
        return {"object": "list", "data": [{"object": "model", "id": profile.id}]
                if process is not None and process.poll() is None else []}

    @app.get("/api/profiles")
    def model_profiles():
        active = profile.id if images is not None or (process is not None and process.poll() is None) else None
        rows = []
        choices = list_profiles()
        if profile.runtime == "wsl2":
            choices = (profile,)
        elif profile.runtime == "vllm":
            choices = (profile, *choices)
        for item in choices:
            if item.id == active:
                reason = None
            elif sys.platform == "win32":
                reason = availability(item)
            else:
                reason = item.reason or "Switching profiles requires the native Windows launcher."
            if item.id == IMAGE_ID and item.id != active and not reason:
                from .images import ImageRuntime
                try:
                    worker = images or ImageRuntime(checkpoint=resolve_artifacts(item, verify=False)[0])
                    reason = worker.missing()
                except (ValueError, OSError, RuntimeError) as exc:
                    reason = str(exc)
            if item.accepts_image and not reason:
                from .images import missing_decoder
                reason = missing_decoder()
            rows.append({"id": item.id, "label": item.label, "runtime": item.runtime,
                         "tool_policy": item.tool_policy, "unavailable_reason": reason})
        return {"active": active, "profiles": rows}

    @app.get("/api/images/status")
    def image_status():
        return images.status() if images is not None else {"enabled": False}

    if images is not None:
        from .images import attach_image_routes

        attach_image_routes(app, images, read_body)

    @app.get("/api/chats")
    def chats():
        return store.chats()

    @app.get("/api/chats/{chat}")
    def transcript(chat: str):
        turns = []
        for batch, events in store.turns(chat):
            turns.append({"prompt": batch[0]["content"], "answer": batch[-1]["content"], "tools": events})
        return turns

    @app.get("/api/connectors")
    async def list_connectors():
        return [row | {"sign_in": links.signins[row["id"]][0] if row["id"] in links.signins else None,
                       "chat_tools": [tool["name"] for tool in allowed_tools(row, profile.tool_policy)]}
                for row in store.connectors()]

    @app.get("/api/stdio-servers")
    def stdio_servers():
        try:
            return list(programs())
        except (ValueError, OSError):
            raise HTTPException(422, "Check the operator's SYMON_STDIO_CONFIG and restart Studio.") from None

    @app.post("/api/connectors")
    async def add(request: Request):
        data = await read_body(request)
        try:
            url = endpoint(data["url"].strip())
        except (AttributeError, KeyError, ValueError):
            raise HTTPException(422, "Use HTTPS without credentials, query or fragment, or select a local connector preset.") from None
        token = data.get("token", "")
        if not isinstance(token, str) or len(token) > 8192 or any(ord(c) < 33 or ord(c) > 126 for c in token):
            raise HTTPException(422, "Invalid bearer token.")
        if token and (url in LOCAL_NO_AUTH_MCP or url.startswith(STDIO_PREFIX)):
            raise HTTPException(422, "This local connector does not accept a bearer token.")
        cid = store.add(url)
        if token:
            Vault(store, cid).write("bearer", token)
        links.start(cid)
        return {"id": cid}

    @app.post("/api/connectors/{cid}/discover")
    async def discover(cid: str, request: Request):
        await read_body(request)
        if not store.get(cid):
            raise HTTPException(404, "Unknown connector.")
        links.start(cid)
        return {"status": "Discovering"}

    @app.post("/api/connectors/{cid}/enabled")
    async def enable(cid: str, request: Request):
        names = (await read_body(request)).get("names")
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            raise HTTPException(422, "Select tools by name.")
        try:
            store.enable(cid, names)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return {"enabled": names}

    @app.post("/api/connectors/{cid}/test-cuda")
    async def test_cuda(cid: str, request: Request):
        if await read_body(request):
            raise HTTPException(422, "The CUDA qualification report does not take arguments.")
        if not store.get(cid):
            raise HTTPException(404, "Unknown connector.")
        try:
            return await links.test_cuda(cid)
        except ConnectorError as exc:
            raise HTTPException(409, str(exc)) from None

    @app.get("/auth/callback/{cid}")
    async def callback(cid: str, request: Request):
        query = request.query_params
        if not links.callback(cid, query.get("code", ""), query.get("state", "")):
            raise HTTPException(400, "This sign-in attempt expired or did not match.")
        return RedirectResponse("/#connectors", status_code=303)

    @app.post("/api/chat")
    async def chat(request: Request):
        nonlocal generating
        if profile.accepts_image:
            from .images import MAX_BODY_BYTES, vision_image_url
            data = await read_body(request, max_bytes=MAX_BODY_BYTES + MAX_JSON_BYTES)
        else:
            data = await read_body(request, max_bytes=chat_body_bytes)
        if any(key in data and data[key] != profile.id for key in ("profile", "model")):
            raise HTTPException(409, "Restart Studio with the requested profile before sending a message.")
        prompt = data.get("prompt")
        try:
            valid_prompt = isinstance(prompt, str) and prompt.strip() and len(prompt.encode()) <= prompt_bytes
        except UnicodeEncodeError:
            valid_prompt = False
        if not valid_prompt:
            raise HTTPException(422, f"Enter a prompt of up to {prompt_bytes} UTF-8 bytes.")
        chat_id = data.get("chat") or uuid.uuid4().hex
        if not isinstance(chat_id, str) or len(chat_id) != 32 or not all(c in "0123456789abcdef" for c in chat_id):
            raise HTTPException(422, "Invalid conversation ID.")
        if process is None:
            raise HTTPException(503, "Image mode reserves the GPU. Use studio.py launch to send chat messages.")
        if process.poll() is not None:
            raise HTTPException(503, "Local GPU server stopped. Relaunch Studio.")
        if generating:
            raise HTTPException(409, "Another reply is in progress.")
        image = None
        if "image" in data:
            if not profile.accepts_image:
                raise HTTPException(422, "Launch a vision profile to attach an image.")
            image = vision_image_url(data["image"])
        generating = True

        async def stream():
            nonlocal generating
            try:
                async for event in generate(chat_id, prompt.strip(), store, links, profile=profile, image=image,
                                            model_api=model_api, check_backend=check_backend):
                    yield json.dumps(event, ensure_ascii=False) + "\n"
            except Exception as exc:
                message = str(exc) if type(exc) is ValueError else "The local model request failed."
                yield json.dumps({"kind": "error", "text": message}) + "\n"
            finally:
                generating = False

        return StreamingResponse(stream(), media_type="application/x-ndjson")

    app.mount("/web", StaticFiles(directory=ROOT / "web"), name="web")
    return app
