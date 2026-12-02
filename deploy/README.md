# Deployment layout

Windows launchers are grouped by platform first: [Windows CUDA](windows/cuda/start-local.ps1) and [Windows Kalshi](windows/kalshi/README.md), plus a [Windows RavenCalc reference connector](../services/connectors/ravencalc/README.md). The root container files are separate from native Windows deployment.

## Proxy status on Windows

| Option | Repository files | What has been verified |
| --- | --- | --- |
| NGINX (Docker Compose) | [nginx.conf](nginx.conf), loaded by the [Dockerfile](Dockerfile) | Wired into the Linux container image for Studio's web UI and API. Full Compose startup on the Windows host is not verified. This is not a native Windows Kalshi proxy. |
| Caddy (native Windows Kalshi) | [Caddyfile](windows/kalshi/Caddyfile), [routes](windows/kalshi/routes.caddy), and [local verification](windows/kalshi/verify_local.py) | Kalshi routing, OAuth discovery, and anonymous 401 checks passed on loopback. The Windows services and public HTTPS deployment are not verified. |
| Microsoft IIS (native Windows Kalshi alternative) | No deploy config or launcher | Selected for native Windows web deployment. Not installed or tested. |

Keep container configuration separate from native Windows deployment. Add any future native proxy config under the relevant Windows component (for Kalshi, under windows/kalshi/). Neither local Studio nor its loopback MCP tests require public ingress.

## Compose deployment

The [Kalshi Windows deployment](windows/kalshi/README.md) has its own Caddy configuration, service definitions, and loopback verification command. The Studio mode controller manages the Compose project independently of those services.

The four services share one project network namespace. The model uses port 8091 and exposes its live CUDA/completion proof on port 8092, both on namespace loopback. The API binds to 127.0.0.1:8765 there. Nginx serves the original web assets and proxies API requests without buffering. Its container port 8080 maps to Windows loopback port 8765.

The inference build verifies the first-party release archive and executable. NVIDIA user-space CUDA 13 libraries and the Python, GCC build stage and nginx images are pinned to Linux amd64 manifest digests. The API installs the version-resolved Python lock. Model bytes and connector encryption keys are mounted read-only from outside the checkout. Chat data uses a separate persistent volume. Docker access stays with the Windows controller.

Extend the stack through the Dockerfile and root Compose file together. New services must be explicitly owned and accounted for in the host controller. Keep only the web ingress published on host loopback. The controller runs pinned Compose v5.8.1 and verifies the Docker Desktop engine, service ownership labels and published bindings. Use the root README for startup and recovery.

<!-- repo-navigation -->
**Previous:** [project map](../README.md#project-map) · **Next:** [run native Windows Studio](LOCAL-BRANDED-STUDIO.md) · [All routes](../README.md#follow-the-project)
