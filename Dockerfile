# Pinned to a release tag so a rebuild cannot change the version without a
# commit (`stable` moved to 1.0.0 on 2026-12-08). Bump deliberately.
FROM nousresearch/hermes-agent:v1.0.8

USER root

# The base keeps uv under /opt/hermes/tools/uv-<version>-linux-x64/, off PATH, so
# ship our own. npm's default global prefix is PM's hash-verified node dir
# (installing there trips `hermes pm doctor`, and its bin/ is off PATH), so global
# CLIs go to /usr/local. npm 12 runs no install scripts by default, which leaves
# claude-code's stub claude.exe in place and posthog-cli without its binary (it
# then tries to download into this root-owned dir), so both are run explicitly.
# claude-code is pinned: DirectSDK 0.5.7 needs >=2.1.354 for the 5.6 models.
COPY --from=ghcr.io/astral-sh/uv:0.12.3 /uv /usr/local/bin/uv
RUN npm install -g --prefix /usr/local @anthropic-ai/claude-code@2.1.355 ntn @upstash/cli vercel @posthog/cli supabase && \
    npm cache clean --force && \
    node /usr/local/lib/node_modules/@anthropic-ai/claude-code/install.cjs && \
    (cd /usr/local/lib/node_modules/@posthog/cli && node ./install.js) && \
    uv pip install --python /opt/hermes/.venv/bin/python --no-cache faster-whisper==1.2.1

# Since v1.0.8 the base venv carries the Python `vercel` package, whose wrapper is
# ahead of /usr/local/bin on PATH and re-downloads the CLI through npx. Point the
# name at the CLI installed above; `python -m vercel` is untouched.
RUN ln -sf /usr/local/bin/vercel /opt/hermes/.venv/bin/vercel

# pnpm: upstream leaves it out of the runtime image (only its build stages use
# it), yet PM's drift check counts it as required on linux-x64. Every `hermes`
# command then warns "install out of sync (pnpm: not installed or outdated)",
# and `hermes pm install --extra ...` refuses before the venv sync. Upstream
# #156311 (open), #152519; still present in 0.23.4. Install it into the sealed
# store at the lockfile's pin. PM routes writes to $HERMES_HOME/tools (the
# volume) while manifest.json marks the tree sealed, so set the manifest aside
# for this one step. ~61 MB. Remove once upstream fixes the check.
RUN set -eu; cd /opt/hermes; \
    mv manifest.json manifest.json.pm-build; \
    HERMES_RUNTIME_DIR=/opt/hermes/tools HERMES_HOME=/tmp/pm-build \
        python3 -c 'from pm import ensure; ensure("pnpm", explicit=True)'; \
    mv manifest.json.pm-build manifest.json; \
    chmod 0644 tools/facts.json; rm -rf /tmp/pm-build; \
    test -x tools/pnpm-*/pnpm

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

# Last step on purpose: a broken image fails here, and Coolify keeps the running
# container. /tmp is left clean and nothing is written to the data volume.
COPY docker/smoke-test.sh /opt/hermes/docker/
RUN setpriv --reuid=hermes --regid=hermes --init-groups /opt/hermes/docker/smoke-test.sh
