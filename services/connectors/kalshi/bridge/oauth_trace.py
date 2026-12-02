"""Opt-in, bounded handoff diagnostics without OAuth request or token data."""

import hmac
import logging
from logging.handlers import RotatingFileHandler
import secrets
import time


class OAuthTrace:
    def __init__(self, logger):
        self._logger = logger
        self._key = secrets.token_bytes(32)

    @classmethod
    def to_file(cls, path):
        logger = logging.Logger("kalshi.oauth.handoff", level=logging.INFO)
        handler = RotatingFileHandler(path, maxBytes=64 * 1024, backupCount=1, encoding="utf-8")
        formatter = logging.Formatter("%(asctime)sZ %(message)s", datefmt="%Y-%m-%dT%H:%M:%S")
        formatter.converter = time.gmtime
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        return cls(logger)

    def flow(self, txn_id):
        if not txn_id or len(txn_id) > 128:
            return "-"
        return hmac.digest(self._key, txn_id.encode("utf-8"), "sha256").hex()[:16]

    @staticmethod
    def surface(request):
        agent = request.headers.get("user-agent", "").lower()
        if "android" in agent:
            return "android"
        if any(device in agent for device in ("iphone", "ipad", "ipod")):
            return "ios"
        return "other"

    def record(self, stage, *, flow="-", surface="-", outcome="-"):
        self._logger.info("stage=%s flow=%s surface=%s outcome=%s", stage, flow, surface, outcome)
