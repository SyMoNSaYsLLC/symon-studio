"""Route metadata, parameter validation, and offline previews."""
import json
import re
from pathlib import Path
from urllib.parse import urlencode

from bridge.kalshi.signing import REST_HOST

PREFIX = "/trade-api/v2"
CATALOG = json.loads(Path(__file__).with_name("endpoint_catalog.json").read_text(encoding="utf-8"))


def detail(operation):
    if operation not in CATALOG:
        raise ValueError("Use a documented Kalshi operation ID")
    route = CATALOG[operation]
    if route.get("excluded"):
        raise ValueError("This operation is excluded from the published API")
    return route


def validate(value, spec):
    kind = spec.get("type")
    if (kind == "string" and (type(value) is not str or
            not spec.get("minLength", 0) <= len(value) <= min(spec.get("maxLength", 2048), 2048))):
        raise ValueError("Invalid string parameter")
    if kind == "integer" and (type(value) is not int or
            not spec.get("minimum", -(2**63)) <= value <= spec.get("maximum", 2**63 - 1)):
        raise ValueError("Invalid integer parameter")
    if kind == "boolean" and type(value) is not bool:
        raise ValueError("Invalid Boolean parameter")
    if kind == "array":
        if not isinstance(value, list) or not spec.get("minItems", 0) <= len(value) <= min(spec.get("maxItems", 50), 50):
            raise ValueError("Invalid list parameter")
        return [validate(x, spec.get("items", {})) for x in value]
    if kind not in ("string", "integer", "boolean"):
        raise ValueError("Unsupported parameter type")
    if "enum" in spec and value not in spec["enum"]:
        raise ValueError("Parameter is outside the supported values")
    return str(value).lower() if kind == "boolean" else value


def request_path(operation, arguments):
    route = detail(operation)
    specs = route["parameters"]
    if not arguments.keys() <= specs.keys() or any(
            spec["required"] and key not in arguments for key, spec in specs.items()):
        raise ValueError("Check the operation's required and allowed parameters")
    path, query = PREFIX + route["path"], {}
    for name, value in arguments.items():
        spec = specs[name]
        field = validate(value, spec)
        if spec["location"] == "path":
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,199}", str(field)):
                raise ValueError("Invalid path identifier")
            path = path.replace("{" + name + "}", str(field))
        elif isinstance(field, list) and not spec["repeat"]:
            query[name] = ",".join(map(str, field))
        else:
            query[name] = field
    if "{" in path:
        raise ValueError("Missing path identifier")
    return path + ("?" + urlencode(query, doseq=True) if query else "")


def preview_write(operation, arguments, body):
    route = detail(operation)
    if route["method"] == "GET":
        raise ValueError("Use a GET tool for lookup operations")
    if not body.keys() <= set(route["body_fields"]) or not set(route["required_body_fields"]) <= body.keys():
        raise ValueError("Check the documented JSON body fields")
    return {"status": "PREVIEW ONLY - NOT SENT", "method": route["method"],
            "url": REST_HOST["production"] + request_path(operation, arguments),
            "headers": {"KALSHI-ACCESS-KEY": "<key ID>", "KALSHI-ACCESS-TIMESTAMP": "<Unix milliseconds>",
                        "KALSHI-ACCESS-SIGNATURE": "<not signed>", "Content-Type": "application/json"},
            "body": body, "expected_success": route["success"]}
