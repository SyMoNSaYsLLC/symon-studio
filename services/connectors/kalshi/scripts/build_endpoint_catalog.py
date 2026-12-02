"""Convert a local Kalshi OpenAPI YAML file to small runtime metadata.

Usage: python -m scripts.build_endpoint_catalog /path/to/predictions.openapi.yaml
Install PyYAML to regenerate; running the bridge does not require it.
"""
import argparse
import json
from pathlib import Path

METHODS = {"get", "post", "put", "patch", "delete"}
FIELDS = ("type", "enum", "minimum", "maximum", "maxLength", "minLength", "maxItems", "minItems")


def build_catalog(spec):
    def resolve(node):
        while "$ref" in node:
            ref = node["$ref"]
            if not ref.startswith("#/"):
                raise ValueError("Only local OpenAPI references are supported")
            node = spec
            for name in ref[2:].split("/"):
                node = node[name.replace("~1", "/").replace("~0", "~")]
        return node

    def fields(node):
        node = resolve(node)
        result = {key: node[key] for key in FIELDS if key in node}
        if "items" in node:
            result["items"] = fields(node["items"])
        return result

    def json_schema(container):
        return resolve(resolve(container).get("content", {}).get("application/json", {}).get("schema", {}))

    catalog = {}
    for path, path_item in spec["paths"].items():
        if not path.startswith("/") or "//" in path or any(ch in path for ch in "?#"):
            raise ValueError(f"Not a fixed API path: {path}")
        for method, operation in path_item.items():
            if method not in METHODS:
                continue
            name = operation["operationId"]
            if name in catalog:
                raise ValueError(f"Duplicate operation ID: {name}")
            parameters = {}
            for p in map(resolve, path_item.get("parameters", []) + operation.get("parameters", [])):
                if p["in"] not in ("path", "query"):
                    raise ValueError(f"Unsupported parameter location for {name}")
                parameters[p["name"]] = dict(location=p["in"], required=bool(p.get("required")),
                                               repeat=p.get("explode", True), **fields(p.get("schema", {})))
            body = json_schema(operation.get("requestBody", {}))
            catalog[name] = {
                "method": method.upper(),
                "path": path,
                "signed": bool(operation.get("security", spec.get("security"))),
                "parameters": parameters,
                "body_fields": sorted(body.get("properties", {})),
                "required_body_fields": sorted(body.get("required", [])),
                "success": {str(code): sorted(json_schema(response).get("properties", {}))
                            for code, response in operation["responses"].items() if str(code).startswith("2")},
            }
            if path_item.get("x-excluded") or operation.get("x-excluded"):
                catalog[name]["excluded"] = True
    return catalog


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1] / "bridge" / "kalshi" / "endpoint_catalog.json")
    parser.add_argument("--check", action="store_true", help="Check instead of rewriting the catalog")
    args = parser.parse_args()
    import yaml
    catalog = build_catalog(yaml.safe_load(args.source.read_text(encoding="utf-8-sig")))
    rendered = json.dumps(catalog, indent=2, sort_keys=True) + "\n"
    if args.check:
        if args.output.read_text(encoding="utf-8") != rendered:
            parser.error("Endpoint catalog does not match the source")
    else:
        args.output.write_text(rendered, encoding="utf-8")
    print(f"{len(catalog)} operations checked")


if __name__ == "__main__":
    main()
