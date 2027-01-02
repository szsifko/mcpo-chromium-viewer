# chromium-viewer

Headless Chromium render service for JavaScript-heavy pages, part of the mcpo stack.

## Endpoints

- `GET /health` – liveness probe
- `POST /render` – render a URL, returns JSON
  - Body: `{ "url": "https://example.com", "wait_until": "networkidle", "screenshot": false, "width": 1280, "height": 900, "timeout_ms": 30000, "extra_wait_ms": 0, "click_selectors": ["button:has-text(\"Akzeptieren\")"] }`
    - `wait_until`: `load` | `domcontentloaded` | `networkidle`
    - `click_selectors`: optional CSS/Playwright-text selectors, tried in order after the page loads (e.g. to dismiss cookie/consent banners); every selector that matches gets clicked
    - `extra_wait_ms`: additional settle time after loading/banner handling
  - Response: `title`, plus either `html` or `screenshot_base64`; `clicked_selectors` lists which selectors were dismissed
  - Auth: `Authorization: Bearer <API_KEY>`

## Deployment

Defined as the `chromium-viewer` service in the stack's `docker-compose.yml`; source code lives in this
repository and is referenced as a sibling build context (`../mcpo-chromium-viewer`).

The container port is bound to the host's LAN IP (`${STACK_HOST_IP}:8012`) and never published on the
WAN interface directly. Open WebUI consumes it through an nginx route — the same pattern as
`internet-fetch` — protected by the shared `MCPO_API_KEY` bearer token:

```yaml
  chromium-viewer:
    build:
      context: ../mcpo-chromium-viewer
    image: mcpo-chromium-viewer
    container_name: mcpo-chromium-viewer
    restart: unless-stopped
    ports:
      - "${STACK_HOST_IP}:8012:8012"
    environment:
      - API_KEY=${MCPO_API_KEY}
    mem_limit: 2g
    cpus: 2
```

The bind address comes from `STACK_HOST_IP` in the stack's `.env` — no host addresses are stored in
this repository. Generate the key once (`openssl rand -hex 32`) if you want a dedicated token instead
of reusing `MCPO_API_KEY`.

Host note: Docker Compose v5 may refuse sibling build contexts outside the project directory. If that
happens, allow filesystem entitlements for builds on the host, e.g.
`export BUILDX_BAKE_ENTITLEMENTS_FS=0` in the deploying user's shell profile.

Base image note: pinned to `python:3.12-slim-bookworm` because Playwright 1.49 does not support Debian
trixie yet.

## Smoke test

```bash
curl -s http://<stack-host>:8012/health
KEY=$(grep MCPO_API_KEY .env | cut -d= -f2)
curl -s -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
     -d '{"url":"https://example.com","wait_until":"load"}' \
     http://<stack-host>:8012/render | head -c 300

# with consent-banner dismissal:
curl -s -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
     -d '{"url":"https://www.geizhals.at/?fs[]=ssd+1tb","wait_until":"networkidle","extra_wait_ms":3000,"click_selectors":["button:has-text(\"Alle akzeptieren\")"]}' \
     http://<stack-host>:8012/render | head -c 300
```
