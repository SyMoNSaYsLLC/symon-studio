"""Allowlisted GET requests for Kalshi account data."""
from bridge.kalshi.endpoint_catalog import detail, request_path
from bridge.kalshi.market_data import get_json
from bridge.kalshi.signing import REST_HOST, Credentials


def get_account(credentials: Credentials, operation, arguments, fetch=get_json):
    route = detail(operation)
    if route["method"] != "GET" or not route["signed"]:
        raise ValueError("Use a documented signed GET operation")
    path = request_path(operation, arguments)
    return {"source": f"Kalshi {credentials.environment} signed REST",
            "data": fetch(REST_HOST[credentials.environment] + path, credentials.headers(path))}
