"""Presentation for the consent response issued by the pinned OAuth SDK."""

from base64 import b64encode
from hashlib import sha256
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from string import Template
from urllib.parse import urlsplit

from fastmcp.server.auth.oauth_proxy.models import ProxyDCRClient


_HERE = Path(__file__).parent
_TEMPLATE = Template((_HERE / "consent.html").read_text(encoding="utf-8"))
_STYLE = (_HERE / "consent.css").read_text(encoding="utf-8")
_CONSENT_SCRIPT = (_HERE / "consent.js").read_text(encoding="utf-8")
_BROWSER_SCRIPT = (_HERE / "browser-handoff.js").read_text(encoding="utf-8")
_MARK = b64encode((_HERE / "consent-mark.png").read_bytes()).decode("ascii")
_CLAUDE_ID = "https://claude.ai/oauth/mcp-oauth-client-metadata"
_CLAUDE_CALLBACK = "https://claude.ai/api/mcp/auth_callback"


class ConsentFields(HTMLParser):
    """Reuse the form data that FastMCP generated with its matching cookies."""

    def __init__(self):
        super().__init__()
        self.in_form = False
        self.fields = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self.in_form = attrs.get("id") == "consentForm"
        if self.in_form and tag == "input" and attrs.get("type") == "hidden":
            name = attrs.get("name")
            if name in ("txn_id", "csrf_token", "submit"):
                self.fields[name] = attrs.get("value", "")

    def handle_endtag(self, tag):
        if tag == "form":
            self.in_form = False


def _source_hash(content):
    return "'sha256-" + b64encode(sha256(content.encode("utf-8")).digest()).decode("ascii") + "'"


def _render(response, title, content, *, script=None):
    response.body = _TEMPLATE.substitute(title=title, styles=_STYLE, mark=_MARK, content=content,
                                         script=f"<script>{script}</script>" if script else "").encode("utf-8")
    response.headers["Content-Length"] = str(len(response.body))
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    # Like the SDK, omit form-action so its validated redirect chain works in
    # browsers that apply form-action to cross-origin OAuth redirects.
    script_source = _source_hash(script) if script else "'none'"
    response.headers["Content-Security-Policy"] = (
        f"default-src 'none'; style-src {_source_hash(_STYLE)}; "
        f"script-src {script_source}; img-src data:; "
        "base-uri 'none'; frame-ancestors 'none'"
    )
    return response


def render_consent(response, fields, transaction, client):
    callback = urlsplit(transaction.client_redirect_uri)
    document = client.cimd_document if isinstance(client, ProxyDCRClient) else None
    verified = (document is not None and callback.scheme == "https"
                and callback.hostname == urlsplit(transaction.client_id).hostname
                and transaction.client_redirect_uri in document.redirect_uris)
    is_claude = (verified and transaction.client_id == _CLAUDE_ID
                 and transaction.client_redirect_uri == _CLAUDE_CALLBACK)
    title = "Claude is requesting access" if is_claude else "An app is requesting access"
    callback_label = "Verified callback domain" if verified else "Callback domain"
    permissions = """<section class="permissions" aria-labelledby="permissions">
      <h2 id="permissions">Read-only portfolio access</h2>
      <ul>
        <li>Cash and portfolio balances</li>
        <li>Settled and unsettled prediction market positions</li>
        <li>Recent prediction market fills</li>
      </ul>
    </section>""" if "read::mcp_portfolio" in transaction.scopes else ""
    inputs = "\n".join(f'<input type="hidden" name="{name}" value="{escape(value)}">'
                       for name, value in fields.items())
    content = f"""{permissions}
    <p class="muted">Continue to kalshi.com to approve portfolio access. Symon exchanges the authorization automatically after you approve it.</p>
    <p class="callback">
      <strong>{callback_label}</strong>
      <code{' class="verified"' if verified else ''}>{escape(callback.hostname or 'Local application')}</code>
    </p>
    <details>
      <summary>Technical details</summary>
      <dl>
        <dt>Client ID</dt><dd>{escape(transaction.client_id)}</dd>
        <dt>Callback URL</dt><dd>{escape(transaction.client_redirect_uri)}</dd>
        <dt>Requested OAuth scopes</dt><dd>{escape(', '.join(transaction.scopes) or 'None')}</dd>
      </dl>
    </details>
    <form id="consentForm" method="post" action="">
      {inputs}
      <div class="actions">
        <button type="submit" name="action" value="approve" class="allow">Allow access</button>
        <button type="submit" name="action" value="deny">Cancel</button>
      </div>
    </form>
    <p id="consentStatus" class="status muted" role="status"></p>"""
    return _render(response, title, content, script=_CONSENT_SCRIPT)


def render_consent_error(response):
    message = ("This browser session could not be verified." if response.status_code == 403
               else "This sign-in request expired or is no longer valid.")
    content = f'<p class="error">{message}</p><p class="muted">Return to the requesting app and start sign-in again.</p>'
    return _render(response, "Sign-in could not continue", content)


def render_browser_handoff(response, authorize_url, surface):
    # Keep the SDK's binding cookie on the response. The provider is opened
    # only after the user chooses how to follow the original authorization URL.
    response.status_code = 200
    del response.headers["Location"]
    response.headers["Content-Type"] = "text/html; charset=utf-8"
    response.headers["X-Frame-Options"] = "DENY"
    if surface == "ios":
        content = f"""<p>Copy the link below, paste it into this tab’s address bar, and tap <strong>Go</strong>. Kalshi will return you to Claude after you approve access.</p>
        <button id="copyKalshiSignIn" class="allow handoff" type="button" hidden>Copy Kalshi sign-in link</button>
        <p id="copyStatus" class="status muted" role="status"></p>
        <details>
          <summary>My sign-in window has no address bar</summary>
          <p>Open <strong>claude.ai</strong> in Safari, Chrome, or on a computer. Choose <strong>Connect</strong> on your existing Symon Kalshi connector and finish sign-in in that browser.</p>
        </details>
        <details id="manualKalshiLink">
          <summary>Copy the link manually</summary>
          <label for="kalshiSignInUrl">Kalshi sign-in link for this attempt</label>
          <textarea id="kalshiSignInUrl" readonly rows="2" spellcheck="false">{escape(authorize_url)}</textarea>
        </details>"""
        return _render(response, "Continue to Kalshi in your browser", content, script=_BROWSER_SCRIPT)
    content = f"""<p class="muted">Finish on kalshi.com and return to Claude from the same browser.</p>
    <a class="allow handoff" href="{escape(authorize_url)}" rel="noreferrer">Open Kalshi sign-in</a>
    <details>
      <summary>Kalshi opened the app</summary>
      <p>If Android opens Kalshi’s app, turn off <strong>Open supported links</strong> for Kalshi in Android’s app settings.</p>
      <p>Open <strong>claude.ai</strong> in your browser and choose <strong>Connect</strong> on the existing bridge.</p>
    </details>"""
    return _render(response, "Continue to Kalshi in your browser", content)
