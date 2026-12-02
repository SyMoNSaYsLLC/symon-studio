# Test the bridge

[Home](../README.md) / Tests

From the repository root:

```bash
python -m pip install -r requirements.txt -r tests/requirements.txt
python -m unittest discover -s tests -v
```

`test_bridge.py` checks OAuth discovery and client registration, denial of
unauthenticated account requests, and per-user token routing for the five
read-only tools. No live credentials are needed. GitHub Actions runs the same tests.

`test_kalshi_account.py` verifies retained pre-OAuth adapter helpers: production
URL selection, signature input, socket subscriptions, and that write previews
never contact Kalshi. Those helpers are not exposed by the OAuth server.

`test_market_data.py` checks unpaginated list handling and hard response limits.
