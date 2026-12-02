# Order Groups: FastMCP wiring examples

Use one pattern for each Kalshi operation: **tool name → HTTP method and URL → signed headers → body → expected response**. Keep `# @mcp.tool` commented out until you intentionally decide what Claude should be able to call. The examples here are not imported by the running server.

## Start with Create Order Group

This offline example builds the request and parses a mock response. It does **not** sign the request, send it, or change your account. The URL points to Kalshi's production hostname so the intended environment is obvious.

```python
import json
from urllib.request import Request

PRODUCTION_BASE = "https://external-api.kalshi.com"

# @mcp.tool  # Not registered. This example is offline.
def create_order_group_example():
    method = "POST"
    path = "/trade-api/v2/portfolio/order_groups/create"
    url = PRODUCTION_BASE + path
    headers = {
        "KALSHI-ACCESS-KEY": "<key ID>",
        "KALSHI-ACCESS-TIMESTAMP": "<Unix milliseconds>",
        "KALSHI-ACCESS-SIGNATURE": "<signature for this request>",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    payload = {"subaccount": 0, "contracts_limit_fp": "10.00"}
    request = Request(url, json.dumps(payload).encode(), headers, method=method)

    # In a real client this would be supplied by the HTTP response.
    # Nothing opens a connection in this example.
    status = 201
    response = json.loads('{"order_group_id":"example-group","subaccount":0}')
    if status != 201 or not response.get("order_group_id"):
        raise ValueError("Expected a 201 with an order_group_id")
    return request, status, response


if __name__ == "__main__":
    request, status, response = create_order_group_example()
    print(request.get_method(), request.full_url)
    print(status, response)
```

Send one limit field. The fixed-point form above is a string; if you send both limit fields, they must agree. For a real signed call, use the API key ID, a fresh timestamp, and a signature over the timestamp, uppercase method, and path **without the query string**. The Kalshi signing key stays on the server; it is not the token Claude uses to access the bridge. See [Kalshi's API key guide](https://docs.kalshi.com/getting_started/api_keys).

## Apply the same pattern to the full Order Groups family

Paths below are relative to `/trade-api/v2`. Every row uses the three Kalshi signing headers. For JSON bodies, also set `Content-Type: application/json`. Replace `{id}` with the exact order group ID. Use the operation-specific status and response instead of assuming every success returns the same fields.

| Operation | Method and path | JSON body | Successful response |
| --- | --- | --- | --- |
| [List groups](https://docs.kalshi.com/api-reference/order-groups/get-order-groups) | `GET /portfolio/order_groups` | None | `200`, `order_groups` |
| [Create group](https://docs.kalshi.com/api-reference/order-groups/create-order-group) | `POST /portfolio/order_groups/create` | `{"subaccount":0,"contracts_limit_fp":"10.00"}` | `201`, `order_group_id` and `subaccount` |
| [Get group](https://docs.kalshi.com/api-reference/order-groups/get-order-group) | `GET /portfolio/order_groups/{id}` | None | `200`, group settings and orders |
| [Update limit](https://docs.kalshi.com/api-reference/order-groups/update-order-group-limit) | `PUT /portfolio/order_groups/{id}/limit` | `{"contracts_limit_fp":"12.00"}` | `200`, no result fields |
| [Reset group](https://docs.kalshi.com/api-reference/order-groups/reset-order-group) | `PUT /portfolio/order_groups/{id}/reset` | `{}` | `200`, no result fields |
| [Trigger group](https://docs.kalshi.com/api-reference/order-groups/trigger-order-group) | `PUT /portfolio/order_groups/{id}/trigger` | `{}` | `200`, no result fields |
| [Delete group](https://docs.kalshi.com/api-reference/order-groups/delete-order-group) | `DELETE /portfolio/order_groups/{id}` | None | `200`, no result fields |

Trigger and delete can affect existing orders. Treat them as separate actions, not as variants of a read. For the next API family, keep the same five fields and one small example; don't duplicate signing logic in every function. See [the active MCP tools](../bridge/server.py) for the difference between a decorated tool and a documented recipe.
