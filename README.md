# hermes (self-hosted deployment)

A customized deployment of [NousResearch Hermes Agent](https://github.com/NousResearch/hermes-agent),
running as a personal assistant reachable over Discord. This repo is **not** a fork of the agent —
it's a thin layer on top of the upstream `nousresearch/hermes-agent` image that adds a few
packages, a Syncthing sidecar, voice support, and an alternate memory provider, then wires it all
up for deployment via Coolify.

> The agent code itself lives in the upstream image. This repo only owns the `Dockerfile`,
> `docker-compose.yaml`, and a couple of content dirs (`hub/`, `skills/`). Everything in
> `/opt/hermes/` inside the container comes from upstream.

---

## Architecture

```
                     ┌───────────────────────────────────────────┐
                     │  Coolify (build + deploy + reverse proxy)   │
                     └───────────────────────────────────────────┘
                                        │ builds Dockerfile, runs compose
              ┌─────────────────────────┴───────────────────────────┐
              ▼                                                       ▼
  ┌───────────────────────────┐                       ┌──────────────────────────┐
  │  hermes (this image)       │                       │  syncthing (linuxserver)  │
  │  - gateway run             │   shared bind mount   │  PUID/PGID 10000          │
  │  - API server :8642        │◄────  ~/.hermes  ────►│  syncs the data dir to    │
  │  - dashboard  :9119        │   (host) → /opt/data  │  your other machines      │
  │  - Discord adapter         │       (hermes)        │       → /data1            │
  │  - memory provider         │                       └──────────────────────────┘
  │  - voice (STT/TTS)         │
  └───────────────────────────┘
```

- **`hermes`** — built from this `Dockerfile`. Runs the gateway, the API server, the Discord
  adapter, the active memory provider, and voice. Container user is `hermes` (UID **10000**),
  whose `$HOME` and `$HERMES_HOME` are both `/opt/data`.
- **`syncthing`** — `lscr.io/linuxserver/syncthing`, mounts the **same** `~/.hermes` host
  directory and syncs it to other devices. Runs as PUID/PGID **10000** to match the hermes user.
- **Shared volume** — `~/.hermes` on the host is bind-mounted into **both** containers
  (`/opt/data` in hermes, `/data1` in syncthing). This is the single source of truth for config,
  memory databases, auth tokens, and caches. It persists across redeploys.

Two domains front the app via the Coolify reverse proxy:
- `hermes-dashboard.aakashe.org` → dashboard (port 9119)
- `hermes-api.aakashe.org` → gateway API (port 8642)

---

## What this image adds on top of upstream

Everything here is in the `Dockerfile`, layered onto a digest-pinned `nousresearch/hermes-agent`.

| Addition | Why | Notes |
|----------|-----|-------|
| `uv` | The base keeps its own uv off `PATH` | Copied from `ghcr.io/astral-sh/uv` |
| `@anthropic-ai/claude-code` (npm, global) | Lets the agent shell out to Claude Code | Postinstall run explicitly, since npm 12 skips install scripts |
| `ntn` (npm, global) | Notion CLI used by the skills | |
| `@upstash/cli` (npm, global) | `upstash` — manage Upstash Redis/QStash/Vector resources | Auth via `UPSTASH_EMAIL` + `UPSTASH_API_KEY` env (or `upstash auth login`) |
| `vercel` (npm, global) | `vercel` / `vc` — deploy and inspect Vercel projects | Auth via `VERCEL_TOKEN` env |
| `@posthog/cli` (npm, global) | `posthog-cli` — PostHog projects, sourcemaps, queries | npm wrapper downloads the Rust binary at install time |
| `supabase` (npm, global) | `supabase` — link projects, push migrations, deploy functions, gen types | Remote commands need no Docker. Only `supabase start` (local stack) needs Docker, which this container does not have |
| `faster-whisper==1.2.1` (uv pip) | Local speech-to-text for Discord voice | Pinned to the exact version Hermes' lazy-deps expects |
| Photon mirror patch | Stops the Photon sidecar crashing on missing modules | See Build-time patches |

### Why packages are baked into the image, not installed at runtime

The container's Python venv (`/opt/hermes/.venv`) lives **inside the image** and is recreated on
every redeploy. Anything installed at runtime (e.g. Hermes' own lazy-deps, or a `pip install` in a
shell session) lands in that ephemeral venv and is **lost on the next deploy**. So every Python
dependency we rely on is pinned in the `Dockerfile`. Persistent *data* (memory DBs, model caches,
auth) lives on the `~/.hermes` volume instead.

### Tooling notes / gotchas baked into the Dockerfile

- **Use `uv pip install`, not `uv sync`.** The upstream venv is built with `uv sync --extra all
  --extra messaging`. `uv sync` reconciles the venv to *exactly* the requested extras — so running
  it again with different extras silently **removes** the messaging (Discord) adapters. Adding a
  package = `uv pip install`, which is additive. (This caused an early outage; see git history
  around PR #6–#9.)
- **The venv has no `pip`.** uv-created venvs don't ship a `pip` binary. Use
  `uv pip install --python /opt/hermes/.venv/bin/python …`.

---

## Memory

Hermes runs **one external memory provider at a time**, selected by `memory.provider` in
`config.yaml`. Built-in `MEMORY.md`/`USER.md` is always active alongside it.

Providers available in this image (discoverable via `hermes memory status`):

| Provider | Type | Notes |
|----------|------|-------|
| **mnemosyne** | local SQLite + vectors | **Currently active.** Zero-cloud, sub-ms. See below. |
| hindsight | self-hosted server | Points at `http://hindsight-api.aakashe.org` (`mode: local_external`). Bank config + missions tuned server-side. |
| honcho, mem0, byterover, holographic | cloud / various | Bundled by upstream; selectable if configured. |

### Mnemosyne (active provider)

[Mnemosyne](https://github.com/AxDSan/Mnemosyne) is a local-first memory system: SQLite with
`sqlite-vec` vector search + FTS5 keyword search, all on the `~/.hermes` volume. No cloud, no API
keys for storage.

- **Data**: `/opt/data/mnemosyne/data/mnemosyne.db` (set explicitly via `MNEMOSYNE_DATA_DIR` in
  compose — the explicit path avoids `~/.hermes` resolving to ephemeral `/root/.hermes` under a
  root context).
- **Embeddings**: `fastembed` running `BAAI/bge-small-en-v1.5` (384-dim ONNX, quantized). Model
  downloads once (~65 MB) to `/opt/data/.hermes/cache/fastembed` on the volume.
- **LLM** (for sleep-cycle summarization / fact extraction): routed through Hermes' auxiliary
  client → resolves to the **`openai-codex`** provider (the Codex subscription), with OpenRouter
  `deepseek/deepseek-v4-flash` as fallback. No local LLM tier is installed (the heavy
  `llama-cpp`/`ctransformers` extra is intentionally omitted).
- **How memory flows**: conversation turns → working memory (FTS-searchable) → consolidated into
  episodic memory + vectors during a `sleep` cycle (auto at the working-memory count threshold, or
  manual `hermes mnemosyne sleep`). Working memories must age past `MNEMOSYNE_WM_TTL_HOURS` before
  they're consolidation-eligible.
- **Triple/KG extraction is regex-based** (zero-LLM, fast but crude). Relationships improve over
  time in *currency* (temporal supersession), *density* (graph accumulates edges), and *confidence*
  (veracity consolidation) — but a clumsy individual parse is not retroactively re-parsed. Clean,
  agent-curated `mnemosyne_remember` calls produce higher-quality facts than the auto-extractor.

Useful commands (from inside the container, as the `hermes` user):
```bash
hermes mnemosyne stats          # working/episodic counts, vec_type
hermes mnemosyne doctor --no-fix # health of sqlite-vec, fastembed, etc.
hermes mnemosyne sleep           # consolidate working → episodic (+vectors)
hermes mnemosyne inspect "query" # search memories
```

### Switching providers

Edit `config.yaml` `memory.provider` (see config notes below for *how* to edit safely), then
either restart hermes or let it re-read on its polling cycle. Switching does **not** migrate data —
each provider has its own store. To carry knowledge across, either re-state durable facts in
conversation (cleanest) or use a provider importer where one exists.

---

## Voice (Discord)

Voice is config-driven; the dependencies are baked into the image.

- **STT**: local **faster-whisper** (`stt.provider: local`, model `base`). Free, private,
  no API key. Model downloads to the volume on first use. Discord audio decode uses libopus +
  PyNaCl + ffmpeg, all present in the base image.
- **TTS**: **ElevenLabs** (`tts.provider: elevenlabs`), using `ELEVENLABS_API_KEY` from the
  environment. Free alternatives (`edge`, `neutts`) are also available in config.
- **Use it**: `/voice join` in your Discord voice channel → speak → transcribed → answered →
  spoken back. `/voice status`, `/voice leave` to manage. The bot needs voice permissions
  (Connect + Speak) and the Message Content intent.
- **Diagnose**: `docker exec hermes /opt/hermes/.venv/bin/python /opt/hermes/scripts/discord-voice-doctor.py`

---

## Camofox browser companion

The agent can drive a real, anti-detection browser — [Camoufox](https://camoufox.com), a Firefox
fork that spoofs fingerprints at the C++ level — with a human-in-the-loop VNC console for
interactive logins (so the agent can later reuse the authenticated session).

This is **not** part of this repo's `docker-compose.yaml`. It runs as its **own Coolify
application**, built from the fork [`aaka3207/camofox-browser`](https://github.com/aaka3207/camofox-browser)
(forked from [`jo-inc/camofox-browser`](https://github.com/jo-inc/camofox-browser)) via the repo's
`Dockerfile.ci` (which self-downloads the Camoufox binary at build time — unlike the default
`Dockerfile`, which needs `make fetch` first). What follows documents the companion app and how
hermes wires up to it.

> The canonical setup is this Coolify application. (An older `docs/camofox-browser.md` in this repo
> describes a standalone `make up` / host `docker run` recipe — that is **not** how it was deployed;
> prefer this section.)

### Fork changes vs upstream

1. **`camofox.config.json`** sets `vnc.enabled: true`, so the VNC apt stack (x11vnc / noVNC /
   websockify) is installed at build time.
2. **`lib/auth.js`** is patched so that when no API key is configured the server treats requests as
   trusted (LAN-only deploy). Hermes sends no auth, and without this camofox returns `403` on the
   `/tabs/:id/evaluate` endpoint for remote callers in production.
3. **A window manager (`openbox`)** is added to the VNC stack ([fork PR #1](https://github.com/aaka3207/camofox-browser/pull/1), merged): `plugins/vnc/apt.txt` installs `openbox`, and
   `plugins/vnc/vnc-watcher.sh` starts it on the active display once x11vnc attaches. Without a WM,
   the Firefox window never holds X keyboard focus, so the noVNC console accepted mouse clicks but
   **dropped all keystrokes** — making interactive logins impossible. The watcher starts openbox
   guarded (only if present) on the same `DISPLAY`, so keyboard input now works.

### Coolify configuration

- **Port mappings** (host): `9377:9377` (REST API) and `6080:6080` (noVNC).
- **Env**:
  - `VNC_BIND=0.0.0.0` — noVNC listens on all interfaces, not just loopback.
  - `CAMOFOX_PROFILE_DIR=/data/profiles`, `CAMOFOX_COOKIES_DIR=/data/cookies`,
    `CAMOFOX_TRACES_DIR=/data/traces` — all on a persistent volume mounted at `/data`.
  - `VNC_PASSWORD` — set (the console is password-protected).
  - `BROWSER_IDLE_TIMEOUT_MS=1800000` — Camoufox idle-shuts-down after **30 min**, raised from the
    5-min default so a manual login session has room before the display (and VNC) disappears (see
    gotcha below).
  - `CAMOFOX_API_KEY` — **intentionally not set** (LAN-trusted; pairs with the `lib/auth.js` patch).
- **Exposure**: no public domain and no router port-forward. **LAN-only by design** — the noVNC
  console can drive a browser logged into your accounts, so it must not be internet-exposed.

### Wiring hermes to camofox

Set `CAMOFOX_URL=http://192.168.1.100:9377` (the LAN address of the camofox app) on the **hermes**
app, then add to `config.yaml` (edited **as the `hermes` user**, never root — see
[Editing config.yaml safely](#editing-configyaml-safely)):

```yaml
browser:
  camofox:
    managed_persistence: true
    user_id: hermes
    session_key: default
```

`user_id` must match the `userId` used when logging in via the VNC console, so the agent inherits
the authenticated session.

### VNC console gotcha (important)

The noVNC console at `http://192.168.1.100:6080/vnc.html` only works **while a browser session is
live**. Camoufox lazy-launches and idle-shuts-down after `BROWSER_IDLE_TIMEOUT_MS`; when it's
asleep, the Xvfb display and x11vnc (port 5900) don't exist, so clicking **Connect** gives "unable
to connect to server" even though the page loads.

To use it: **first start a session** (have the agent open a page, or `POST /tabs`), then connect
promptly. This deploy sets `BROWSER_IDLE_TIMEOUT_MS=1800000` (30 min) so a manual login has room;
raise further (or `0` = never) at the cost of Firefox staying resident (~350 MB). The console is
password-protected via `VNC_PASSWORD`. Keyboard input works because the VNC stack now starts a
window manager (openbox) — see fork change #3 above; without it the window never holds focus and
keystrokes are dropped.

---

## MCP bridge (`hermes-mcp`)

The `hermes-mcp` compose service runs [mlennie/hermes-mcp](https://github.com/mlennie/hermes-mcp), which lets MCP clients ask the running agent to do things through the gateway API. Its tools are `hermes_ask`, `hermes_check`, `hermes_cancel` and `hermes_reset`. Use `async_mode` on `hermes_ask` for long tasks; jobs are held in memory and lost on restart.

- **Access:** it has no published port or domain. MetaMCP reaches it at `http://hermes-mcp:8765/mcp` with `MCP_BEARER_TOKEN`.
- **MetaMCP namespace:** give it its own namespace and endpoint. Hermes connects through the `hermes` namespace, so adding it there would let Hermes call itself.
- **Risk:** the bearer token and that MetaMCP endpoint's key each give near-full control of Hermes, including its terminal. Treat them like production credentials.
- **Coolify:** set `MCP_BEARER_TOKEN`, `HERMES_MCP_OAUTH_CLIENT_ID` and `HERMES_MCP_OAUTH_CLIENT_SECRET` as runtime-only. Generate them with `hermes-mcp mint-bearer-token` and `hermes-mcp mint-client`. The OAuth values are required at startup but unused.

---

## Configuration

Runtime config lives on the volume, **not** in this repo:

- **`/opt/data/config.yaml`** — all agent settings (model, memory, voice, skills, …). This is
  `$HERMES_HOME/config.yaml`.
- **`/opt/data/.env`** — secrets (also injected as container env via Coolify).
- **`/opt/data/auth.json`** — OAuth tokens / credential pool (e.g. the `openai-codex` subscription
  login). Managed via `hermes auth`.

### Editing config.yaml safely

⚠️ **Always edit as the `hermes` user (UID 10000), never as root.** Because the same `~/.hermes`
dir is shared with the Syncthing container (which chowns it to `10000:10000`), a file rewritten by
root gets `root:root` ownership and the hermes process can no longer read it — you'll see
repeating `gateway.config: Failed to process config.yaml — Permission denied` warnings and the app
silently falls back to defaults (ignoring every override).

```bash
# correct: edit as hermes
docker exec -it -u hermes hermes vi /opt/data/config.yaml

# if a file ends up root-owned, fix from the host:
sudo chown 10000:10000 /path/to/.hermes/config.yaml
```

Hermes re-reads `config.yaml` on a short polling cycle, so most changes apply without a restart.

---

## Deployment (Coolify)

- **Build pack**: dockercompose, building this repo's `Dockerfile` + `docker-compose.yaml`.
- **Env vars**: all the `${...}` values in compose are set in Coolify (API keys, Discord token,
  gateway secret, etc.).
- **Post-deployment command** (runs after each deploy, in the `hermes` container):
  ```bash
  runuser -u hermes -- brv providers connect openrouter --api-key $OPENROUTER_API_KEY --model openai/gpt-oss-120b:free
  ```
  `runuser -u hermes` is required — running it as root writes brv's credentials to
  `/root/.local/share/brv` instead of the hermes user's store, where they're not seen.
- **Healthcheck**: the `hermes` service healthchecks `GET http://127.0.0.1:8642/health` (returns
  `{"status":"ok"}`). Coolify and `docker ps` report `healthy`/`unhealthy` accordingly.

### Startup ordering

`hermes` has `depends_on: { syncthing: { condition: service_healthy } }`. Syncthing chowns the
shared volume to `10000:10000` on startup; gating hermes on syncthing's healthcheck ensures the
chown finishes before hermes reads `config.yaml`, avoiding a permission race on fresh deploys.

### Operational notes

- **Build failures with `exit code 255` mid-`npm install`** are usually a transient
  buildkit/Coolify cancellation (not a Dockerfile error) — the old container keeps serving. Just
  redeploy; it typically succeeds on retry.
- **Docker healthchecks don't auto-restart unhealthy containers.** If a container goes unhealthy
  (e.g. an app process wedged after an unclean reboot), it stays up-but-unhealthy until manually
  restarted (`docker restart <name>`). Add an `autoheal` sidecar if you want self-healing.
- **After an unclean host reboot**, Coolify's own Postgres may need a minute of WAL recovery;
  `coolify` (the app) can come up before the DB is ready and sit unhealthy — a `docker restart
  coolify` clears it.

### Build-time patches

The only build-time patch left is the Photon sidecar mirror list (`docker/photon-mirror-patch.py`),
which adds the `.mjs` modules upstream's `_MIRROR_FILES` omits. It verifies the result and fails the
build if it can't, and it no-ops once upstream fixes the list. The earlier openai SDK,
Codex transport and Mnemosyne patches are gone: Hermes now reads the Codex stream without the SDK
helper that crashed, and Mnemosyne is no longer in the image. The Cognee plugin and the hermes-lcm
#588 boot guard left with the `dinefile` profile, so the image uses the base's own entrypoint.

---

## Common operations

```bash
# shell into the running container as the hermes user
docker exec -it -u hermes hermes bash

# tail logs
docker logs -f hermes

# health
curl -fsS https://hermes-api.aakashe.org/health      # {"status":"ok",...}
docker inspect --format '{{.State.Health.Status}}' hermes

# memory
docker exec -u hermes hermes hermes memory status
docker exec -u hermes hermes hermes mnemosyne stats
```

Container names on the Coolify host are suffixed (e.g. `hermes-tgg4k0sc8wgocck08cc4s4cg-…`); use
`docker ps --format '{{.Names}}' | grep '^hermes-'` to resolve the current one.

---

## Repo contents

| Path | Purpose |
|------|---------|
| `Dockerfile` | The custom image (upstream + the additions above) |
| `docker-compose.yaml` | hermes service, volume, healthchecks, env |
| `hub/` | Hermes hub content (SOP, changelog, notion link) |
| `skills/` | Custom agent skills |

## License

The upstream Hermes Agent is governed by its own license. This repo only contains deployment
configuration and custom content.
