# Pinned by digest, not :latest: this is v0.22.5 (manifest list, amd64 + arm64).
# Bump deliberately, after a test build.
FROM nousresearch/hermes-agent@sha256:9c5561579f3ffdf333401797094ac3a743738d6c25d40f4331c7bf77b694238d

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
# Still missing send-format.mjs and stream-staleness.mjs at v0.22.5 and upstream
# main (checked 2026-11-03). Fails the build if it can't hold; no-ops once fixed.
COPY docker/photon-mirror-patch.py /opt/hermes/docker/
RUN /opt/hermes/.venv/bin/python /opt/hermes/docker/photon-mirror-patch.py

# Login shells: /etc/profile resets PATH to the Debian default, dropping the exec
# shim and the venv. Restore them.
RUN printf '%s\n' \
        '# hermes-agent: restore image PATH in login shells (profile resets it)' \
        'export PATH="/opt/hermes/bin:/opt/hermes/.venv/bin:/opt/data/.local/bin:$PATH"' \
        > /etc/profile.d/99-hermes-path.sh
