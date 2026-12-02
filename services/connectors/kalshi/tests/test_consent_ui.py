"""Exercise the branded consent page through the real Kalshi bridge routes."""

from base64 import b64encode
from hashlib import sha256
from html.parser import HTMLParser
import re
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fastmcp.server.auth import OAuthProxy
from fastmcp.server.auth.cimd import CIMDDocument, CIMDFetcher
from key_value.aio.stores.memory import MemoryStore
from starlette.testclient import TestClient

from bridge.oauth_server import KALSHI_MCP_URL, PORTFOLIO_SCOPE, PUBLIC_BASE_URL, create_app

PATH = "/mcp/kalshi"
ORIGIN = "https://symoneural.com"
CLAUDE_ID = "https://claude.ai/oauth/mcp-oauth-client-metadata"
CLAUDE_CALLBACK = "https://claude.ai/api/mcp/auth_callback"


class ConsentPage(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.forms = []
        self.links = []
        self.textareas = {}
        self.fields = {}
        self.actions = {}
        self.details = False
        self.text = []
        self._action = None
        self._textarea = None
        self._style = False
        self.feed(source)

    def handle_starttag(self, tag, values):
        attrs = dict(values)
        if tag == "form":
            self.forms.append(attrs)
        elif tag == "a":
            self.links.append(attrs)
        elif tag == "textarea":
            self._textarea = attrs.get("id")
            self.textareas[self._textarea] = (attrs, [])
        elif tag == "input":
            self.fields[attrs.get("name")] = (attrs.get("type"), attrs.get("value"))
        elif tag == "button" and attrs.get("name") == "action":
            self._action = attrs.get("value")
            self.actions[self._action] = []
        elif tag == "details":
            self.details = True
        elif tag == "style":
            self._style = True

    def handle_endtag(self, tag):
        if tag == "button":
            self._action = None
        elif tag == "textarea":
            self._textarea = None
        elif tag == "style":
            self._style = False

    def handle_data(self, value):
        if not self._style:
            self.text.append(value)
        if self._action is not None:
            self.actions[self._action].append(value)
        if self._textarea is not None:
            self.textareas[self._textarea][1].append(value)

    @property
    def visible(self):
        return " ".join(" ".join(self.text).split())

    @property
    def form_values(self):
        return {name: value for name, (_, value) in self.fields.items()}


class ConsentUITest(unittest.TestCase):
    def setUp(self):
        identity = CIMDDocument(
            client_id=CLAUDE_ID,
            client_name="Claude",
            redirect_uris=[CLAUDE_CALLBACK],
            token_endpoint_auth_method="none",
        )

        async def fetch(_fetcher, client_id):
            self.assertEqual(client_id, CLAUDE_ID)
            return identity

        self.enterContext(patch.object(CIMDFetcher, "fetch", fetch))
        app = create_app(jwt_signing_key="fixture" * 8, client_storage=MemoryStore())
        self.browser = self.enterContext(TestClient(app, base_url=ORIGIN, follow_redirects=False))

    def authorize(self, redirect=CLAUDE_CALLBACK):
        return self.browser.get(PATH + "/authorize", params={
            "client_id": CLAUDE_ID,
            "redirect_uri": redirect,
            "response_type": "code",
            "scope": PORTFOLIO_SCOPE,
            "state": "fixture-client-state",
            "code_challenge": "x" * 43,
            "code_challenge_method": "S256",
            "resource": PUBLIC_BASE_URL,
        })

    def consent(self):
        response = self.authorize()
        self.assertEqual(response.status_code, 302)
        location = urlsplit(response.headers["Location"])
        self.assertEqual(location.path, PATH + "/consent")
        self.assertIn(location.netloc, ("", "symoneural.com"))
        response = self.browser.get(location.path, params=parse_qs(location.query))
        self.assertEqual(response.status_code, 200)
        return response, ConsentPage(response.text)

    def assert_secure_html(self, response, status):
        self.assertEqual(response.status_code, status)
        self.assertTrue(response.headers["Content-Type"].startswith("text/html"))
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertEqual(int(response.headers["Content-Length"]), len(response.content))
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
        policy = response.headers["Content-Security-Policy"]
        self.assertIn("frame-ancestors 'none'", policy)
        style = re.search(rb"<style\b[^>]*>(.*?)</style>", response.content, re.DOTALL)
        self.assertIsNotNone(style)
        self.assertIn("style-src 'sha256-" + b64encode(sha256(style[1]).digest()).decode() + "'", policy)
        script = re.search(rb"<script\b[^>]*>(.*?)</script>", response.content, re.DOTALL)
        if status == 200:
            self.assertIsNotNone(script)
            self.assertIn("script-src 'sha256-" + b64encode(sha256(script[1]).digest()).decode() + "'", policy)
        else:
            self.assertIsNone(script)
            self.assertIn("script-src 'none'", policy)
        self.assertTrue("Kalshi" in ConsentPage(response.text).visible)

    def test_claude_consent_preserves_fields_disclosures_and_cookie(self):
        response, page = self.consent()
        self.assert_secure_html(response, 200)
        self.assertTrue("Claude" in page.visible)
        self.assertTrue(CLAUDE_CALLBACK in page.visible)
        self.assertTrue("verified" in page.visible.casefold())
        self.assertTrue(PORTFOLIO_SCOPE in page.visible)
        self.assertTrue(page.details)
        self.assertEqual(len(page.forms), 1)
        self.assertEqual(page.forms[0].get("method", "").lower(), "post")
        self.assertEqual(page.forms[0].get("action", ""), "")
        self.assertEqual(set(page.fields), {"txn_id", "csrf_token", "submit"})
        for kind, value in page.fields.values():
            self.assertEqual(kind, "hidden")
            self.assertTrue(bool(value))
        self.assertEqual(page.form_values["submit"], "true")
        self.assertEqual({action: " ".join(" ".join(text).split()) for action, text in page.actions.items()},
                         {"approve": "Allow access", "deny": "Cancel"})
        cookies = response.headers.get_list("Set-Cookie")
        self.assertTrue(any(
            "mcp_consent_state_" in cookie.casefold()
            and all(attribute in cookie.casefold() for attribute in ("secure", "httponly", "samesite=lax"))
            for cookie in cookies
        ))

    def test_allow_hands_off_to_kalshi_and_keeps_resource_scope_and_pkce(self):
        _, page = self.consent()
        response = self.browser.post(PATH + "/consent", data={**page.form_values, "action": "approve"})
        self.assertEqual(response.status_code, 302)
        target = urlsplit(response.headers["Location"])
        queries = parse_qs(target.query)
        self.assertEqual((target.scheme, target.hostname, target.path), ("https", "kalshi.com", "/oauth/authorize"))
        self.assertEqual(queries.get("resource"), [KALSHI_MCP_URL])
        self.assertEqual(queries.get("scope"), [PORTFOLIO_SCOPE])
        self.assertEqual(queries.get("code_challenge_method"), ["S256"])
        self.assertTrue(bool(queries.get("code_challenge")))

    def test_mobile_allow_presents_original_provider_url_without_redirecting(self):
        sdk_consent = OAuthProxy._handle_consent
        for platform, agent in (
            ("ios", "Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X)"),
            ("android", "Mozilla/5.0 (Linux; Android 15) Chrome/135 Mobile Safari/537.36"),
        ):
            with self.subTest(platform=platform):
                original_urls = []

                async def capture_redirect(proxy, request):
                    redirect = await sdk_consent(proxy, request)
                    original_urls.append(redirect.headers["Location"])
                    return redirect

                _, page = self.consent()
                with patch.object(OAuthProxy, "_handle_consent", capture_redirect):
                    response = self.browser.post(PATH + "/consent", headers={"User-Agent": agent},
                                                 data={**page.form_values, "action": "approve"})
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("Location", response.headers)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
                handoff = ConsentPage(response.text)
                self.assertEqual(handoff.forms, [])
                if platform == "ios":
                    self.assert_secure_html(response, 200)
                    self.assertEqual(handoff.links, [])
                    self.assertTrue("Continue to Kalshi in your browser" in handoff.visible)
                    copy_button = re.search(r"<button\b[^>]*>\s*Copy Kalshi sign-in link\s*</button>", response.text)
                    self.assertIsNotNone(copy_button)
                    attrs, contents = handoff.textareas["kalshiSignInUrl"]
                    self.assertIn("readonly", attrs)
                    provider_url = "".join(contents)
                else:
                    self.assertTrue("Continue to Kalshi in your browser" in handoff.visible)
                    self.assertEqual(handoff.textareas, {})
                    self.assertIn("script-src 'none'", response.headers["Content-Security-Policy"])
                    self.assertNotIn("<script", response.text)
                    self.assertEqual(len(handoff.links), 1)
                    self.assertEqual(handoff.links[0]["rel"], "noreferrer")
                    self.assertNotIn("target", handoff.links[0])
                    provider_url = handoff.links[0]["href"]
                self.assertTrue([provider_url] == original_urls, "handoff changed the original provider URL")
                provider = urlsplit(provider_url)
                self.assertEqual((provider.scheme, provider.netloc, provider.path),
                                 ("https", "kalshi.com", "/oauth/authorize"))
                query = parse_qs(provider.query)
                self.assertEqual(query["state"], [page.form_values["txn_id"]])
                self.assertEqual(query["redirect_uri"], [PUBLIC_BASE_URL + "/auth/callback"])
                self.assertEqual(query["resource"], [KALSHI_MCP_URL])
                self.assertEqual(query["scope"], [PORTFOLIO_SCOPE])
                self.assertEqual(query["code_challenge_method"], ["S256"])
                self.assertTrue(any("mcp_consent_binding_" in cookie.casefold()
                                    and "samesite=lax" in cookie.casefold()
                                    and "secure" in cookie.casefold() and "httponly" in cookie.casefold()
                                    for cookie in response.headers.get_list("Set-Cookie")))
                replay = self.browser.post(PATH + "/consent", headers={"User-Agent": agent},
                                           data={**page.form_values, "action": "approve"})
                self.assertEqual(replay.status_code, 400)

    def test_cancel_returns_access_denied_to_verified_claude_callback(self):
        _, page = self.consent()
        response = self.browser.post(PATH + "/consent", headers={"User-Agent": "Mozilla/5.0 (iPhone)"},
                                     data={**page.form_values, "action": "deny"})
        self.assertEqual(response.status_code, 302)
        result = urlsplit(response.headers["Location"])
        self.assertEqual(result._replace(query="", fragment="").geturl(), CLAUDE_CALLBACK)
        query = parse_qs(result.query)
        self.assertEqual(query.get("error"), ["access_denied"])
        self.assertEqual(query.get("state"), ["fixture-client-state"])
        self.assertNotIn("code", query)

    def test_missing_cookie_leaves_consent_denied(self):
        _, page = self.consent()
        self.browser.cookies.clear()
        response = self.browser.post(PATH + "/consent", data={**page.form_values, "action": "approve"})
        self.assert_secure_html(response, 403)
        self.assertNotIn("Location", response.headers)
        self.assertEqual(ConsentPage(response.text).forms, [])

    def test_unknown_transaction_leaves_consent_denied(self):
        response = self.browser.get(PATH + "/consent", params={"txn_id": "fixture-unknown-transaction"})
        self.assert_secure_html(response, 400)
        self.assertNotIn("Location", response.headers)
        self.assertEqual(ConsentPage(response.text).forms, [])

    def test_unpublished_claude_callback_remains_denied(self):
        response = self.authorize("https://claude.ai/api/mcp/unpublished_callback")
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("Location", response.headers)


if __name__ == "__main__":
    unittest.main()
