"""Check fixed OAuth trace stages and ensure transient credentials stay out of logs."""

import base64
import hashlib
from html import unescape
import logging
import re
import secrets
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fastmcp.server.auth import OAuthProxy
from fastmcp.server.auth.cimd import CIMDDocument, CIMDFetcher
from key_value.aio.stores.memory import MemoryStore
from starlette.testclient import TestClient

from bridge.consent_ui import ConsentFields
from bridge.oauth_server import (
    KALSHI_ISSUER, KALSHI_MCP_URL, PORTFOLIO_SCOPE, PUBLIC_BASE_URL, KalshiRateLimit, create_app,
)
from bridge.oauth_trace import OAuthTrace

PATH = "/mcp/kalshi"
ORIGIN = "https://symoneural.com"
CLAUDE_ID = "https://claude.ai/oauth/mcp-oauth-client-metadata"
CLAUDE_CALLBACK = "https://claude.ai/api/mcp/auth_callback"


class OAuthTraceTest(unittest.TestCase):
    def setUp(self):
        self.log = logging.getLogger("kalshi.tests.oauth_trace")
        self.trace = OAuthTrace(self.log)
        self.client_state = "fixture-client-state-" + secrets.token_urlsafe(30)
        self.provider_code = "fixture-provider-code-" + secrets.token_urlsafe(30)
        self.access = "fixture-access-" + secrets.token_urlsafe(30)
        self.refresh = "fixture-refresh-" + secrets.token_urlsafe(30)
        self.verifier = secrets.token_urlsafe(48)
        self.account_reads = 0
        self.sensitive = {self.client_state, self.provider_code, self.access, self.refresh, self.verifier}

        identity = CIMDDocument(
            client_id=CLAUDE_ID, client_name="Claude", redirect_uris=[CLAUDE_CALLBACK],
            token_endpoint_auth_method="none",
        )

        async def fetch_identity(_fetcher, client_id):
            self.assertEqual(client_id, CLAUDE_ID)
            return identity

        async def read_account(name, args, token):
            self.assertEqual(name, "get_balance")
            self.assertEqual(args, {})
            self.assertTrue(token == self.access, "unexpected synthetic upstream credential")
            self.account_reads += 1
            if self.account_reads > 1:
                raise KalshiRateLimit
            return {"marker": "fixture_balance_response"}

        self.enterContext(patch.object(CIMDFetcher, "fetch", fetch_identity))
        app = create_app(jwt_signing_key=secrets.token_urlsafe(64), client_storage=MemoryStore(),
                         upstream_call=read_account, trace=self.trace)
        self.browser = self.enterContext(TestClient(app, base_url=ORIGIN, follow_redirects=False))

    def remember_cookies(self):
        self.sensitive.update(cookie.value for cookie in self.browser.cookies.jar)

    def authorize_and_consent(self, *, mobile=False):
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(self.verifier.encode()).digest()
        ).rstrip(b"=").decode()
        response = self.browser.get(PATH + "/authorize", params={
            "client_id": CLAUDE_ID, "redirect_uri": CLAUDE_CALLBACK, "response_type": "code",
            "scope": PORTFOLIO_SCOPE, "state": self.client_state, "resource": PUBLIC_BASE_URL,
            "code_challenge": challenge, "code_challenge_method": "S256",
        })
        self.assertEqual(response.status_code, 302)
        location = urlsplit(response.headers["Location"])
        self.assertEqual(location.path, PATH + "/consent")
        response = self.browser.get(location.path, params=parse_qs(location.query))
        self.assertEqual(response.status_code, 200)
        self.remember_cookies()

        form = ConsentFields()
        form.feed(response.text)
        self.sensitive.update((form.fields["txn_id"], form.fields["csrf_token"]))
        headers = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X)"} if mobile else {}
        approved = self.browser.post(PATH + "/consent", headers=headers, data={**form.fields, "action": "approve"})
        self.remember_cookies()
        if mobile:
            self.assertEqual(approved.status_code, 200)
            self.assertNotIn("Location", approved.headers)
            field = re.search(r'<textarea\b[^>]*\bid="kalshiSignInUrl"[^>]*>(.*?)</textarea>',
                              approved.text, re.DOTALL)
            self.assertIsNotNone(field)
            target = urlsplit(unescape(field[1]))
        else:
            self.assertEqual(approved.status_code, 302)
            target = urlsplit(approved.headers["Location"])
        self.assertEqual((target.scheme, target.hostname, target.path), ("https", "kalshi.com", "/oauth/authorize"))
        provider_state = parse_qs(target.query)["state"][0]
        self.assertTrue(provider_state == form.fields["txn_id"], "bridge state did not match its consent")
        return provider_state

    def callback(self, state):
        return self.browser.get(PATH + "/auth/callback", params={"code": self.provider_code, "state": state})

    def assert_logs_are_redacted(self, captured):
        lines = [record.getMessage() for record in captured.records]
        for marker in self.sensitive:
            self.assertTrue(all(marker not in line for line in lines), "trace exposed a synthetic credential or state")
        return lines

    def stage_lines(self, lines, stage):
        matches = [line for line in lines if re.search(r"\b" + re.escape(stage) + r"\b", line)]
        self.assertTrue(matches, f"missing trace stage {stage}")
        return matches

    def test_consent_handoff_without_a_callback(self):
        with self.assertLogs(self.log, level="INFO") as captured:
            provider_state = self.authorize_and_consent()

        lines = self.assert_logs_are_redacted(captured)
        handoff = self.stage_lines(lines, "kalshi_redirect")
        alias = self.trace.flow(provider_state)
        self.assertTrue(alias and alias != provider_state, "flow should use a redacted alias")
        self.assertTrue(any(alias in line for line in handoff))
        self.assertTrue(all("kalshi_callback" not in line and "provider_exchange" not in line for line in lines))

    def test_callback_without_browser_binding_reports_failure_before_exchange(self):
        with self.assertLogs(self.log, level="INFO") as captured:
            provider_state = self.authorize_and_consent()
            self.browser.cookies.clear()
            response = self.callback(provider_state)
            self.assertEqual(response.status_code, 403)
            self.assertNotIn("Location", response.headers)

        lines = self.assert_logs_are_redacted(captured)
        alias = self.trace.flow(provider_state)
        self.assertTrue(any(alias in line for line in self.stage_lines(lines, "kalshi_callback")))
        binding = self.stage_lines(lines, "browser_binding")
        self.assertTrue(any(re.search(r"(?:missing|absent|invalid|failed|denied|reject|blocked|mismatch)",
                                     line, re.IGNORECASE) for line in binding))
        self.assertTrue(all("provider_exchange" not in line and "claude_redirect" not in line for line in lines))

    def test_synthetic_exchange_and_read_report_the_remaining_redacted_stages(self):
        test = self

        class FixtureProvider:
            async def fetch_token(self, *, url, code, redirect_uri, resource, **_params):
                test.assertEqual(url, KALSHI_ISSUER + "/v1/oauth/token")
                test.assertTrue(code == test.provider_code, "unexpected synthetic provider code")
                test.assertEqual(redirect_uri, PUBLIC_BASE_URL + "/auth/callback")
                test.assertEqual(resource, KALSHI_MCP_URL)
                return {"access_token": test.access, "refresh_token": test.refresh,
                        "token_type": "Bearer", "scope": PORTFOLIO_SCOPE,
                        "expires_in": 600, "refresh_expires_in": 3600}

            async def aclose(self):
                pass

        with (
            patch.object(OAuthProxy, "_create_upstream_oauth_client", return_value=FixtureProvider()),
            self.assertLogs(self.log, level="INFO") as captured,
        ):
            provider_state = self.authorize_and_consent(mobile=True)
            response = self.callback(provider_state)
            self.assertEqual(response.status_code, 302)
            location = urlsplit(response.headers["Location"])
            self.assertEqual(location._replace(query="", fragment="").geturl(), CLAUDE_CALLBACK)
            query = parse_qs(location.query)
            self.assertTrue(query["state"] == [self.client_state], "downstream state did not match")
            downstream_code = query["code"][0]
            self.sensitive.add(downstream_code)

            response = self.browser.post(PATH + "/token", data={
                "grant_type": "authorization_code", "client_id": CLAUDE_ID,
                "redirect_uri": CLAUDE_CALLBACK, "code": downstream_code, "code_verifier": self.verifier,
            })
            self.assertEqual(response.status_code, 200)
            tokens = response.json()
            self.sensitive.update((tokens["access_token"], tokens["refresh_token"]))
            headers = {
                "Authorization": "Bearer " + tokens["access_token"],
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": "2025-11-25",
            }
            request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": "get_balance", "arguments": {}}}
            tools = self.browser.post(PATH, headers=headers,
                                      json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
            self.assertEqual(tools.status_code, 200)
            self.assertIn('"get_balance"', tools.text)
            self.assertIn('"readOnlyHint":true', tools.text)
            self.assertEqual(self.account_reads, 0)

            response = self.browser.post(PATH, headers=headers, json=request)
            self.assertEqual(response.status_code, 200)
            self.assertTrue("fixture_balance_response" in response.text)
            self.assertEqual(self.account_reads, 1)

            unsigned = self.browser.post(PATH, json=request)
            self.assertEqual(unsigned.status_code, 401)
            self.assertNotIn("fixture_balance_response", unsigned.text)

            rate_limited = self.browser.post(PATH, headers=headers, json=request)
            self.assertEqual(rate_limited.status_code, 200)
            self.assertIn('"isError":true', rate_limited.text)
            self.assertIn("Kalshi is rate limiting requests", rate_limited.text)
            self.assertNotIn("WWW-Authenticate", rate_limited.headers)
            self.assertNotIn("fixture_balance_response", rate_limited.text)
            self.assertEqual(self.account_reads, 2)

        lines = self.assert_logs_are_redacted(captured)
        for stage in ("kalshi_browser_handoff", "kalshi_callback", "browser_binding", "provider_exchange",
                      "claude_redirect", "claude_token", "balance_call"):
            self.stage_lines(lines, stage)


if __name__ == "__main__":
    unittest.main()
