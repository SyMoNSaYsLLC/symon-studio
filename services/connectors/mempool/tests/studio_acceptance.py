"""Opt-in Windows GPU acceptance through Studio's real chat loop and a fixed stdio child."""
import argparse
import asyncio
from contextlib import asynccontextmanager
from datetime import date
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import uuid

CONNECTOR = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(CONNECTOR), str(CONNECTOR.parents[2])]

from backend import Backend
from services.connectors.client import Connectors
from smoke import stdio_session
from studio_app.chat import generate
from studio_app.store import Store


class AcceptanceStdio(Connectors):
    """Use this one child session with Studio's existing discovery and enabled-tool checks."""
    def __init__(self, store, session):
        super().__init__(store)
        self.child = session

    @asynccontextmanager
    async def session(self, row, *, interactive=False):
        if row["url"] != "stdio:symon-blockchain":
            raise ValueError("This acceptance host supports only its fixed Bitcoin child.")
        yield self.child


async def chat_turn(backend):
    env = {"SYMON_MEMPOOL_BACKEND": backend.source}
    if backend.source == "self_hosted":
        env["SYMON_MEMPOOL_BASE_URL"] = backend.api_url
    with TemporaryDirectory() as directory:
        store = Store(Path(directory) / "studio.sqlite3")
        async with stdio_session(env) as child:
            links = AcceptanceStdio(store, child)
            cid = store.add("stdio:symon-blockchain")
            await links.discover(cid)
            expected = {"get_block_tip_height", "sample_stream"}
            store.enable(cid, list(expected))

            chat = uuid.uuid4().hex
            completed = set()
            done = False
            prompt = ("Use both enabled tools once. Read the current Bitcoin tip height and take one "
                      "live stats frame with sample_stream (stream stats, limit 1, seconds 5). "
                      "Then briefly report the height and one observed statistic.")
            async with asyncio.timeout(180):
                async for event in generate(chat, prompt, store, links):
                    if event["kind"] == "tool":
                        if event["status"] == "Failed":
                            raise RuntimeError("Studio tool call failed: " + event["name"])
                        if event["status"] == "Completed":
                            completed.add(event["name"])
                    elif event["kind"] == "done":
                        done = event["model"] == "symon-1.0-20b"
            if not done or completed != expected:
                raise RuntimeError("The model did not complete both requested calls and a final answer.")
            [(messages, _)] = store.turns(chat)
            outputs = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
            if not all(data.get("source") == backend.source for data in outputs):
                raise RuntimeError("Model tool results did not identify the selected backend.")
            if not any(type(data.get("data")) is int and data["data"] > 0 for data in outputs):
                raise RuntimeError("The model received no valid tip height.")
            if not any(data.get("continuous") is False and data.get("stream") == "stats"
                       and len(data["frames"]) == 1 for data in outputs):
                raise RuntimeError("The model received no one-frame stats sample.")
            for name in sorted(completed):
                print(date.today().isoformat(), name, "PASS")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--run-live", action="store_true", required=True,
                     help="Start the pinned local GPU model and contact the explicitly selected Bitcoin backend.")
    cli.parse_args()
    config = Backend.from_env()
    from runtime.launch import serving_model
    with serving_model():
        asyncio.run(chat_turn(config))
