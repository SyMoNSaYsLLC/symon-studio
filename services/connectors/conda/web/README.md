# Symon CUDA MCP: web development

This adapter uses the same CUDA guide and portability modules as local stdio. It exposes only reference/search and caller-supplied comparison. No host data, shell commands, files, model access, or credentials are exposed. Local Conda package/compiler diagnostics remain stdio-only.

To exercise the web transport without opening a port, from the parent MCP directory run Studio's Python with `-B -m web.smoke`. No process is configured to listen. Before any external deployment, review authentication, network access, logging, isolation, and consent separately. Sharing a local build does not require starting this adapter.
