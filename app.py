"""Render service (chromium-viewer).

Thin HTTP API around Playwright so other services can request rendered
pages from JavaScript-heavy sites and receive plain HTML or a PNG
screenshot. Bind internally only; protect with a bearer token like the
other services in the mcpo stack.

Optionally dismisses cookie/consent banners before extraction by clicking
the provided CSS/text selectors (see RenderRequest.clickSelectors).
"""

import base64
import os

from fastapi import Depends, FastAPI, HTTPException, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from playwright.async_api import async_playwright

API_KEY = os.environ.get("API_KEY") or os.environ.get("CHROMIUM_VIEWER_KEY", "")
MAX_HTML_BYTES = 2 * 1024 * 1024  # keep responses bounded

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


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.post("/render")
async def render(req: RenderRequest, _: None = Depends(require_key)) -> dict:
    pw = await async_playwright().start()
    browser = None
    try:
        browser = await pw.chromium.launch(args=["--no-sandbox"])
        page = await browser.new_page(
            viewport={"width": req.width, "height": req.height}
        )
        await page.goto(req.url, timeout=req.timeout_ms, wait_until=req.wait_until)

        # Dismiss cookie/consent banners when selectors are provided.
        clicked = []
        for selector in req.click_selectors:
            try:
                locator = page.locator(selector).first
                if await locator.is_visible(timeout=2000):
                    await locator.click(timeout=3000)
                    clicked.append(selector)
                    # Let post-consent content load.
                    await page.wait_for_load_state(
                        "networkidle", timeout=min(req.timeout_ms, 15000)
                    )
            except Exception:  # noqa: BLE001 - best effort per selector
                continue

        if req.extra_wait_ms > 0:
            await page.wait_for_timeout(req.extra_wait_ms)

        result = {
            "url": req.url,
            "title": await page.title(),
            "clicked_selectors": clicked,
        }
        if req.screenshot:
            png = await page.screenshot(full_page=False)
            result["screenshot_base64"] = base64.b64encode(png).decode()
        else:
            result["html"] = (await page.content())[:MAX_HTML_BYTES]
        return result
    finally:
        if browser is not None:
            await browser.close()
        await pw.stop()