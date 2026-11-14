# Tracks the upstream `stable` channel (tagged releases only, no rcs). A rebuild
# with --pull picks up the newest release; check `docker inspect` for the version.
FROM nousresearch/hermes-agent:stable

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

# rtk compresses terminal-tool output before Hermes reads it. The binary lives in
# the image; the rtk-rewrite plugin and its plugins.enabled entry live on the data
# volume (`rtk init --agent hermes`, run once as the hermes user). Without the
# binary on PATH the plugin warns and registers no hook, so nothing breaks.
ADD --checksum=sha256:70fee7b4a548c43dde94c77e2335550981b0bc2fb013691d8c8109b5bd0eda37 \
    https://github.com/rtk-ai/rtk/releases/download/v1.2.0/rtk-x86_64-unknown-linux-musl.tar.gz /tmp/rtk.tar.gz
RUN tar -xzf /tmp/rtk.tar.gz -C /usr/local/bin rtk && rm /tmp/rtk.tar.gz && rtk --version

# Photon sidecar: upstream's _MIRROR_FILES omits modules that index.mjs imports,
# so the copy mirrored onto the data volume crashes with ERR_MODULE_NOT_FOUND.
# Still missing send-format.mjs and stream-staleness.mjs at v0.22.6 (checked
# 2026-11-03). Fails the build if it can't hold; no-ops once fixed.
COPY docker/photon-mirror-patch.py /opt/hermes/docker/
RUN /opt/hermes/.venv/bin/python /opt/hermes/docker/photon-mirror-patch.py
