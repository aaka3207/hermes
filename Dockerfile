# Pinned by digest, not :latest: this is v0.23.0 (manifest list, amd64 + arm64).
# Bump deliberately, after a test build.
FROM nousresearch/hermes-agent@sha256:adb7890916de63245523492be8f68f9d2095fecbec4e2a6dab7960381f0fc002

USER root

# The base keeps uv under /opt/hermes/tools/uv-<version>-linux-x64/, off PATH, so
# ship our own. npm's default global prefix is PM's hash-verified node dir
# (installing there trips `hermes pm doctor`, and its bin/ is off PATH), so global
# CLIs go to /usr/local. npm 12 runs no install scripts by default, which leaves
# claude-code's stub claude.exe in place, so its postinstall is run explicitly.
COPY --from=ghcr.io/astral-sh/uv:0.12.3 /uv /usr/local/bin/uv
RUN npm install -g --prefix /usr/local @anthropic-ai/claude-code ntn @upstash/cli vercel @posthog/cli supabase && \
    npm cache clean --force && \
    node /usr/local/lib/node_modules/@anthropic-ai/claude-code/install.cjs && \
    uv pip install --python /opt/hermes/.venv/bin/python --no-cache faster-whisper==1.2.1

# Photon sidecar: upstream's _MIRROR_FILES omits modules that index.mjs imports,
# so the copy mirrored onto the data volume crashes with ERR_MODULE_NOT_FOUND.
# Still missing send-format.mjs and stream-staleness.mjs at v0.22.6 (checked
# 2026-11-03). Fails the build if it can't hold; no-ops once fixed.
COPY docker/photon-mirror-patch.py /opt/hermes/docker/
RUN /opt/hermes/.venv/bin/python /opt/hermes/docker/photon-mirror-patch.py
