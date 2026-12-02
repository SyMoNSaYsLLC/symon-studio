# Compose deployment

The [Kalshi Windows deployment](kalshi/windows/README.md) has its own Caddy configuration, service definitions, and loopback verification command. The Studio mode controller manages the Compose project independently of those services.

The four services share one project network namespace. The model uses port 8091 and exposes its live CUDA/completion proof on port 8092, both on namespace loopback. The API binds to 127.0.0.1:8765 there. Nginx serves the original web assets and proxies API requests without buffering. Its container port 8080 maps to Windows loopback port 8765.

The inference build verifies the first-party release archive and executable. NVIDIA user-space CUDA 13 libraries and the Python, GCC build stage and nginx images are pinned to Linux amd64 manifest digests. The API installs the version-resolved Python lock. Model bytes and connector encryption keys are mounted read-only from outside the checkout. Chat data uses a separate persistent volume. Docker access stays with the Windows controller.

Extend the stack through the Dockerfile and root Compose file together. New services must be explicitly owned and accounted for in the host controller. Keep only the web ingress published on host loopback. The controller runs pinned Compose v5.8.1 and verifies the Docker Desktop engine, service ownership labels and published bindings. Use the root README for startup and recovery.
