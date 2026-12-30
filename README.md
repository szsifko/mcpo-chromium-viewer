# chromium-viewer

Headless Chromium render service for JavaScript-heavy pages, part of the mcpo stack.

## Endpoints

- `GET /health` – liveness probe
- `POST /render` – render a URL, returns JSON
  - Body: `{ "url": "https://example.com", "wait_until": "networkidle", "screenshot": false, "width": 1280, "height": 900, "timeout_ms": 30000 }`
  - Auth: `Authorization: Bearer <API_KEY>`

## Deployment

Add to `/opt/mcpo/docker-compose.yml` (bind internally only!):

```yaml
  chromium-viewer:
    build:
      context: ../mcpo-chromium-viewer
    image: mcpo-chromium-viewer
    container_name: mcpo-chromium-viewer
    restart: unless-stopped
    ports:
      - "127.0.0.1:8012:8012"
    environment:
      - API_KEY=${MCPO_API_KEY}
    mem_limit: 2g
    cpus: 2
```

Generate the key once (`openssl rand -hex 32`) if you want a dedicated token instead of reusing `MCPO_API_KEY`.

## Smoke test

```bash
curl -s http://127.0.0.1:8012/health
curl -s -H "Authorization: Bearer $MCPO_API_KEY" -H "Content-Type: application/json" \
     -d '{"url":"https://example.com","wait_until":"load"}' \
     http://127.0.0.1:8012/render
```
