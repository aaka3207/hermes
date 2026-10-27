# Tailscale Phase 2: proxy runbook (2026-10-27)

Phase 2 of [the prep doc](tailscale-private-access-prep-2026-10-19.md). It changes how Traefik gets certificates, adds a tailnet-only allowlist to the `https` entrypoint, and requests one wildcard cert. **No name becomes private in this phase.** Every app today is on `http://` (the tunnel), and the only router on `https` is Coolify's `catchall`, so nothing users see changes.

Cost: **one proxy restart**, a few seconds of downtime for every domain. Everything happens in the Coolify UI, with no SSH writes.

## What's on the server now (read 2026-10-27)

- Traefik 3.6.25. Command flags are as in `/data/coolify/proxy/docker-compose.yml` (written 2026-08-09). Resolver `letsencrypt` uses the HTTP challenge.
- `acme.json` (41 KB) holds a production Let's Encrypt account plus three stale certs: `mnemosyne`, `mnemosyne-mcp` and `cognee`.
- Dynamic configs: `coolify.yaml`, `default_redirect_503.yaml` (the `catchall` router on `http` and `https`, `certResolver: letsencrypt`) and an unused `Caddyfile`.
- Routers on `https`: only `catchall@file`.
- `coolify` network: IPv4 `10.0.1.0/24` plus IPv6 ULA `fd2d:5653:7765::/64`. External IPv6 traffic to `[::]:443` is DNATed with its source preserved, so a public `2600:…` client meets the allowlist and is refused.

## Design choices in this runbook

- **Separate staging resolver.** `letsencrypt-staging` stores into its own `acme-staging.json`. The test never touches the production account in `acme.json`. Once staging works, switching to production is a **dynamic-config edit with no second restart**.
- **`letsencrypt` switches to DNS-01 in the same restart.** Nothing uses it on `https` today, apart from `catchall`, which has no domain, so this is safe. Coolify's generated labels keep the resolver name.
- **`8080:8080` is dropped.** Nothing listens on it (`api.insecure=false`, no 8080 entrypoint).
- **Labels follow Coolify's saved, unapplied settings** (`traefik.enable=false`, no dashboard router). See prep doc section 1: this closes the Traefik API on `Host: traefik-coolify-proxy`.

## Preflight (checked 2026-10-27)

| Check | Result |
|---|---|
| Coolify's saved proxy config (`servers.proxy.last_saved_proxy_configuration`) vs the running compose | Differs only in labels: `traefik.enable=false`, dashboard router removed. **The Step 2 file is the saved config plus the Phase 2 changes.** |
| Proxy container: outbound DNS to `1.1.1.1:53` | OK (`aakashe.org` NS are `andy`/`elle.ns.cloudflare.com`) |
| Proxy container: HTTPS to `api.cloudflare.com` | OK |
| Cloudflare zone records | `*` and `coolify` (tunnel CNAMEs), `homeassistant` (another machine's tunnel). There's no apex record, which DNS-01 doesn't need. |
| Docker firewall backend | `iptables`, userland proxy on. External traffic (LAN, tailnet, public IPv6) is DNATed with its source preserved, and only loopback/hairpin goes through docker-proxy. This is what makes the allowlist meaningful. It's inferred, not packet-tested, so **check 4 below is the proof.** |
| `https` routers today | only `catchall@file`, so the allowlist affects nothing users see |

Before Step 2, check the token on the Mac (this doesn't print the token):

```bash
read -s CFT; curl -s -H "Authorization: Bearer $CFT" https://api.cloudflare.com/client/v4/user/tokens/verify | grep -o '"status":"[a-z]*"'; unset CFT
```

You want `"status":"active"`.

## Step 0: back up (in the server shell)

```bash
docker exec coolify-proxy cp /traefik/acme.json /traefik/backups/acme.json.2026-10-27
docker exec coolify-proxy cp /traefik/docker-compose.yml /traefik/backups/docker-compose.yml.2026-10-27
```

## Step 1: add two dynamic configs

Coolify → Servers → localhost → Proxy → **Dynamic Configurations** → Add. These load live, with no restart. Until Step 2 restarts the proxy, the wildcard router will log "resolver letsencrypt-staging does not exist". That error is expected and harmless.

**`tailnet-only.yaml`**

```yaml
http:
  middlewares:
    tailnet-only:
      ipAllowList:
        sourceRange:
          - "100.64.0.0/10"        # tailnet IPv4
          - "fd7a:115c:a1e0::/48"  # tailnet IPv6 (homeserver is fd7a:115c:a1e0::d83a:3158)
          - "10.0.0.0/8"           # this host's Docker networks: containers calling private names
```

**`wildcard-cert.yaml`** (Coolify's wildcard recipe, pointed at staging first)

```yaml
http:
  routers:
    wildcard-aakashe-org:
      rule: 'HostRegexp(`[a-z0-9-]+\.aakashe\.org`)'
      entryPoints:
        - https
      priority: 1
      service: wildcard-placeholder
      tls:
        certResolver: letsencrypt-staging
        domains:
          - main: aakashe.org
            sans:
              - '*.aakashe.org'
  services:
    wildcard-placeholder:
      loadBalancer:
        servers: []
```

## Step 2: edit the proxy compose and restart

Coolify → Servers → localhost → Proxy → **Configuration**. Replace the file with the version below, pasting in the token from 2026-10-27. Then **Save** and **Restart Proxy**.

```yaml
name: coolify-proxy
networks:
  coolify:
    external: true
services:
  traefik:
    container_name: coolify-proxy
    image: 'traefik:v3.6'
    restart: unless-stopped
    extra_hosts:
      - 'host.docker.internal:host-gateway'
    networks:
      - coolify
    ports:
      - '80:80'
      - '443:443'
      - '443:443/udp'
    environment:
      - CF_DNS_API_TOKEN=<paste token>
    healthcheck:
      test: 'wget -qO- http://localhost:80/ping || exit 1'
      interval: 4s
      timeout: 2s
      retries: 5
    volumes:
      - '/var/run/docker.sock:/var/run/docker.sock:ro'
      - '/data/coolify/proxy/:/traefik'
    command:
      - '--ping=true'
      - '--ping.entrypoint=http'
      - '--api.dashboard=true'
      - '--entrypoints.http.address=:80'
      - '--entrypoints.https.address=:443'
      - '--entrypoints.http.http.encodequerysemicolons=true'
      - '--entryPoints.http.http2.maxConcurrentStreams=250'
      - '--entrypoints.https.http.encodequerysemicolons=true'
      - '--entryPoints.https.http2.maxConcurrentStreams=250'
      - '--entrypoints.https.http3'
      - '--entrypoints.https.http.middlewares=tailnet-only@file'
      - '--providers.file.directory=/traefik/dynamic/'
      - '--providers.file.watch=true'
      - '--certificatesresolvers.letsencrypt.acme.dnschallenge.provider=cloudflare'
      - '--certificatesresolvers.letsencrypt.acme.dnschallenge.resolvers=1.1.1.1:53,1.0.0.1:53'
      - '--certificatesresolvers.letsencrypt.acme.storage=/traefik/acme.json'
      - '--certificatesresolvers.letsencrypt-staging.acme.caserver=https://acme-staging-v02.api.letsencrypt.org/directory'
      - '--certificatesresolvers.letsencrypt-staging.acme.dnschallenge.provider=cloudflare'
      - '--certificatesresolvers.letsencrypt-staging.acme.dnschallenge.resolvers=1.1.1.1:53,1.0.0.1:53'
      - '--certificatesresolvers.letsencrypt-staging.acme.storage=/traefik/acme-staging.json'
      - '--api.insecure=false'
      - '--providers.docker=true'
      - '--providers.docker.exposedbydefault=false'
    labels:
      - traefik.enable=false
      - coolify.managed=true
      - coolify.proxy=true
```

Diff against the running file:
- `+ environment: CF_DNS_API_TOKEN`
- `+ --entrypoints.https.http.middlewares=tailnet-only@file`
- `- httpchallenge` (both flags), `+ dnschallenge.provider=cloudflare` and `resolvers` on `letsencrypt`
- `+` four `letsencrypt-staging` flags
- `- '8080:8080'`
- labels: `traefik.enable=true` becomes `false`, and the three `traefik.http.routers.traefik.*` / `services.traefik.*` labels are removed

## Step 3: verify (tell Claude, who can run these read-only)

1. **Proxy healthy:** `docker ps --filter name=coolify-proxy` shows `healthy`. `docker logs coolify-proxy 2>&1 | grep -iE 'error|acme'` has no errors apart from Step 1's transient one.
2. **Staging cert issued:** the logs show the `aakashe.org` + `*.aakashe.org` certificate obtained for `letsencrypt-staging`. `acme-staging.json` exists and is not empty.
3. **On the tailnet (Mac, Tailscale on):**
   `curl -skv --resolve x.aakashe.org:443:100.91.49.87 https://x.aakashe.org/ 2>&1 | grep -E 'issuer|subject|< HTTP'`
   should show issuer `(STAGING)`, subject `aakashe.org`, and **503**: the placeholder answered, so the allowlist let the request through.
4. **On the LAN without Tailscale (Mac, Tailscale off):**
   `curl -sk -o /dev/null -w '%{http_code}\n' --resolve x.aakashe.org:443:192.168.1.100 https://x.aakashe.org/`
   should return **403** (blocked by the allowlist).
   **If this returns 503, stop.** It means Traefik sees LAN clients with a Docker `10.x` source, so the `10.0.0.0/8` entry would let everyone in. Remove `10.0.0.0/8` from `tailnet-only.yaml` (it reloads live), re-test, and switch Phase 3's container callers to internal Docker names (prep doc 2.4, alternative).
5. **Public names via the tunnel are unchanged:** `metamcp.aakashe.org` returns 307, `coolify.aakashe.org` returns 302 and opens the web terminal, and `homeassistant.aakashe.org` returns 200.

## Step 4: switch the wildcard cert to production (one more restart)

1. Edit `wildcard-cert.yaml` in Dynamic Configurations: change `certResolver: letsencrypt-staging` to `certResolver: letsencrypt`.
2. In the proxy Configuration, remove the four `letsencrypt-staging` flags. Save, then **Restart Proxy**.

Step 1 alone does nothing. Learned 2026-10-27: Traefik skips an ACME request when *any* loaded certificate already covers the domains, and the staging wildcard does. The router switched to `letsencrypt` but kept serving the staging cert, and nothing was requested. Removing the staging resolver and restarting unloads that cert, so the production request goes out.

Verify: `acme.json` gains `aakashe.org` + `*.aakashe.org` under `letsencrypt`, and check 3 shows a real Let's Encrypt issuer, not `(STAGING)`. `acme-staging.json` can be deleted afterwards.

Also from that run: Coolify's **Save** writes the compose file but doesn't apply it. Only **Restart Proxy** recreates the container, so check that `docker inspect coolify-proxy --format '{{.Created}}'` changed. A token entered with quotes (`CF_DNS_API_TOKEN='…'`) keeps the quotes in list-style compose `environment`, and Cloudflare answers `6111: Invalid format for Authorization header`.

## Rollback

- **Before or after Step 2:** paste back `backups/docker-compose.yml.2026-10-27` (the running file above, with `httpchallenge`, `8080` and the old labels), save, and restart. Then delete the two dynamic configs.
- **Cert trouble only:** delete `wildcard-cert.yaml`. Nothing depends on it until Phase 3.
- **Allowlist trouble only:** remove the `--entrypoints.https.http.middlewares` flag and restart.

## Watch-outs

- **Coolify's proxy "Reset to default"** would wipe these flags and the env var. Don't press it. If you do, re-apply Step 2.
- **The token lives in the proxy compose**, in plaintext on disk (`/data/coolify/proxy/docker-compose.yml`, root-only). It is scoped to DNS edit on one zone, so if it leaks, revoke it in Cloudflare and paste in a new one.
- **Per-app certs in Phase 3:** when an app moves to `https://`, its router carries `certresolver=letsencrypt` for its own host. Traefik should see that the wildcard already covers it and log "No ACME certificate generation required". Verify this on the `ov` pilot. If it requests a per-host cert anyway, that is harmless, but the name appears in CT logs.
- **Docker range (10/8):** if you test from the server itself against `192.168.1.100:443`, the request arrives via docker-proxy with a `10.x` source and is **allowed**. That's expected, so use the Mac for the LAN test.
