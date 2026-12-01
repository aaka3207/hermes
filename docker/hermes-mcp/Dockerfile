# MCP bridge to the Hermes gateway: github.com/mlennie/hermes-mcp.
# Pinned to a commit because PyPI's 0.4.0 predates the September OAuth fixes.
FROM python:3.12-slim@sha256:b18b261e1b4974b4f321451ad5251ded85abb22c2b8b262da527dda1d031ab30

ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY session_id_patch.py /tmp/session_id_patch.py
# The patch fails the build if upstream's server.py no longer matches it.
RUN pip install "https://github.com/mlennie/hermes-mcp/archive/6998b108e1094a5e911dced9dbe1d705a9bdc9e5.tar.gz" && \
    python /tmp/session_id_patch.py && \
    rm /tmp/session_id_patch.py && \
    useradd --create-home --uid 10001 hermes-mcp

USER hermes-mcp
EXPOSE 8765
CMD ["hermes-mcp", "serve"]
