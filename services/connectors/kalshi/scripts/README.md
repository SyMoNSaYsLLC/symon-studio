# Maintenance scripts

[Home](../README.md) / Scripts

[build_endpoint_catalog.py](build_endpoint_catalog.py) regenerates the [endpoint catalog](../bridge/kalshi/endpoint_catalog.json) from a local Kalshi Predictions OpenAPI YAML file. The running bridge does not need the YAML or PyYAML.

Get the intended spec version from the [Kalshi documentation index](https://docs.kalshi.com/llms.txt#openapi-specs), save it outside the repo, and run from the repository root:

```bash
python -m pip install PyYAML
python -m scripts.build_endpoint_catalog /path/to/predictions.openapi.yaml
python -m scripts.build_endpoint_catalog /path/to/predictions.openapi.yaml --check
```

Review the generated diff before committing. A catalog entry does not automatically expose a market-data tool. Update the [adapter routes](../bridge/kalshi/README.md) and their tests as needed. For another maintenance script, document its input, output, and how to check it here.
