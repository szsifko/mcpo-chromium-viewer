"""Render service (chromium-viewer).

Thin HTTP API around Playwright so other services can request rendered
pages from JavaScript-heavy sites and receive plain HTML or a PNG
screenshot. Bind internally only; protect with a bearer token like the
other services in the mcpo stack.

The same functionality is additionally exposed as a native MCP server
(streamable HTTP) mounted under /mcp, so Open WebUI can use it directly
as a tool server without an extra wrapper container.
"""

import base64
import os

from fastapi import Depends, FastAPI, HTTPException, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from playwright.async_api import async_playwright
from fastmcp import FastMCP

API_KEY = os.environ.get("API_KEY") or os.environ.get("CHROMIUM_VIEWER_KEY", "")
MAX_HTML_BYTES = 2 * 1024 * 1024  # keep responses bounded
DEFAULT_MAX_TEXT_CHARS = 40_000  # truncation for MCP tool results

app = FastAPI(title="chromium-viewer")
bearer = HTTPBearer(auto_error=False)


class RenderRequest(BaseModel):
    url: str
    wait_until: str = "networkidle"  # load | domcontentloaded | networkidle
    screenshot: bool = False
    width: int = 1280
    height: int = 900
    timeout_ms: int = 30000
    # Optional consent-banner handling: selectors tried in order after load.
    # Playwright text syntax works too, e.g. 'button:has-text("Akzeptieren")'.
    click_selectors: list[str] = []
    # Extra settle time (ms) after banner dismissal / final navigation.
    extra_wait_ms: int = 0


async def require_key(
    creds: HTTPAuthorizationCredentials | None = Security(bearer),
) -> None:
    if not API_KEY:
        raise HTTPException(status_code=500, detail="API_KEY not configured")
    if creds is None or creds.credentials != API_KEY:
        raise HTTPException(status_code=401, detail="invalid api key")


async def _run_render(
    url: str,
    wait_until: str,
    timeout_ms: int,
    width: int,
    height: int,
    screenshot: bool,
    click_selectors: list[str],
    extra_wait_ms: int,
) -> dict:
    """Core Playwright routine shared by the REST and MCP entry points."""
    pw = await async_playwright().start()
    browser = None
    try:
        browser = await pw.chromium.launch(args=["--no-sandbox"])
        page = await browser.new_page(viewport={"width": width, "height": height})
        await page.goto(url, timeout=timeout_ms, wait_until=wait_until)

        # Dismiss cookie/consent banners when selectors are provided.
        clicked = []
        for selector in click_selectors:
            try:
                locator = page.locator(selector).first
                if await locator.is_visible(timeout=2000):
                    await locator.click(timeout=3000)
                    clicked.append(selector)
                    # Let post-consent content load.
                    await page.wait_for_load_state(
                        "networkidle", timeout=min(timeout_ms, 15000)
                    )
            except Exception:  # noqa: BLE001 - best effort per selector
                continue

        if extra_wait_ms > 0:
            await page.wait_for_timeout(extra_wait_ms)

        result = {
            "url": url,
            "title": await page.title(),
            "clicked_selectors": clicked,
        }
        if screenshot:
            png = await page.screenshot(full_page=False)
            result["screenshot_base64"] = base64.b64encode(png).decode()
        else:
            result["html"] = (await page.content())[:MAX_HTML_BYTES]
        return result
    finally:
        if browser is not None:
            await browser.close()
        await pw.stop()


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.post("/render")
async def render(req: RenderRequest, _: None = Depends(require_key)) -> dict:
    return await _run_render(
        req.url,
        req.wait_until,
        req.timeout_ms,
        req.width,
        req.height,
        req.screenshot,
        req.click_selectors,
        req.extra_wait_ms,
    )


# ---------------------------------------------------------------------------
# Native MCP server (streamable HTTP), mounted under /mcp for Open WebUI.
# ---------------------------------------------------------------------------

mcp = FastMCP("chromium-viewer")


@mcp.tool
async def render_webpage(
    url: str,
    wait_until: str = "networkidle",
    timeout_ms: int = 30000,
    extra_wait_ms: int = 0,
    click_selectors: list[str] | None = None,
    max_chars: int = DEFAULT_MAX_TEXT_CHARS,
) -> dict:
    """Render a web page in headless Chromium and return title plus HTML text.

    Use this for JavaScript-heavy pages that need real rendering. Cookie
    banners can be dismissed by passing CSS or Playwright text selectors in
    click_selectors. The returned HTML is truncated to max_chars characters.
    """
    result = await _run_render(
        url, wait_until, timeout_ms, 1280, 900, False, click_selectors or [], extra_wait_ms
    )
    html = result.pop("html", "") or ""
    result["truncated"] = len(html) > max_chars
    result["html"] = html[:max_chars]
    return result


@mcp.tool
async def screenshot_webpage(
    url: str,
    wait_until: str = "networkidle",
    timeout_ms: int = 30000,
    width: int = 1280,
    height: int = 900,
    extra_wait_ms: int = 0,
) -> dict:
    """Render a web page in headless Chromium and return a PNG screenshot as base64."""
    result = await _run_render(
        url, wait_until, timeout_ms, width, height, True, [], extra_wait_ms
    )
    result.pop("html", None)
    return result


@mcp.tool
async def viewer_health() -> dict:
    """Return the health status of the chromium-viewer service."""
    return {"status": "ok"}


class BearerAuthForMcp:
    """Pure-ASGI middleware guarding /mcp with the same bearer token.

    Deliberately not based on BaseHTTPMiddleware so that SSE streaming of
    the MCP transport is not buffered or broken.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("path", "").startswith("/mcp"):
            headers = {
                key.decode(): value.decode()
                for key, value in scope.get("headers", [])
            }
            if API_KEY and headers.get("authorization", "") != f"Bearer {API_KEY}":
                body = b'{"detail":"invalid api key"}'
                await send(
                    {
                        "type": "http.response.start",
                        "status": 401,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode()),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


app.add_middleware(BearerAuthForMcp)
app.mount("/mcp", mcp.streamable_http_app())