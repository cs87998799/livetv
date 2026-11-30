"""
Rangdhonu public stream URL detector.
Records only media URLs exposed during ordinary, unauthenticated browsing.
Does not bypass login, subscriptions, DRM, geo-blocks, or access controls.
"""
import asyncio
import json
import re
from datetime import datetime, timezone
from urllib.parse import urlparse
from playwright.async_api import async_playwright

START_URL = "https://livesports.rangdhonu.live/"
PORTAL_URLS = [
    START_URL,
    "https://sonylivbd.indiansserials.com/",
    "https://willowtv.rangdhonu.live/",
    "https://primesports.indiansserials.com/",
    "https://sports.indiansserials.com/",
]
OUTPUT_M3U = "rangdhonu_playlist.m3u"
OUTPUT_JSON = "detected_streams.json"

MEDIA_RE = re.compile(r"\.(?:m3u8|mpd|mp4|m4v|webm)(?:$|[?#])", re.I)
SKIP_RE = re.compile(r"(google-analytics|doubleclick|segment|\.ts(?:$|\?)|\.m4s(?:$|\?))", re.I)

def candidate(url):
    try:
        parsed = urlparse(url)
        return (
            parsed.scheme in ("http", "https")
            and bool(parsed.netloc)
            and bool(MEDIA_RE.search(url))
            and not SKIP_RE.search(url)
        )
    except Exception:
        return False

async def inspect_page(browser, url, found):
    context = await browser.new_context(
        viewport={"width": 1365, "height": 900},
        user_agent=("Mozilla/5.0 (X11; Linux x86_64) "
                    "AppleWebKit/537.36 Chrome/131.0 Safari/537.36")
    )
    page = await context.new_page()

    def save(url_value, status=None, content_type=""):
        media_type = (content_type or "").lower()
        is_media_type = any(token in media_type for token in (
            "mpegurl", "vnd.apple.mpegurl", "dash+xml", "video/mp4",
            "video/webm", "application/octet-stream"
        ))
        if candidate(url_value) or (url_value.startswith(("http://", "https://")) and is_media_type):
            found[url_value] = {
                "url": url_value,
                "status": status,
                "content_type": content_type,
                "source_page": page.url,
            }

    page.on("request", lambda req: save(req.url))
    page.on("response", lambda res: save(
        res.url, res.status, res.headers.get("content-type", "")
    ))

    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(8000)
        print(f"Loaded page: {page.url}")
        print(f"Frames: {[frame.url for frame in page.frames]}")

        # Click only public navigation, filters, and event/watch controls.
        labels = re.compile(
            r"^(all|live|live now|upcoming|football|cricket|watch|play|"
            r"watch now|view|match|event|sony.?liv|willow|prime sports)$",
            re.I
        )
        controls = page.locator("button, a, [role='button']")
        total = min(await controls.count(), 80)
        for index in range(total):
            try:
                item = controls.nth(index)
                if not await item.is_visible(timeout=300):
                    continue
                label = (await item.inner_text(timeout=500)).strip()
                if not label or len(label) > 50 or not labels.match(label):
                    continue
                await item.click(timeout=1500)
                await page.wait_for_timeout(2500)
            except Exception:
                continue

        # Let player/network requests settle after public controls are selected.
        await page.wait_for_timeout(20000)
        print(f"Finished page: {page.url}; frames: {[frame.url for frame in page.frames]}")
    except Exception as exc:
        print(f"Warning inspecting {url}: {exc}")
    finally:
        await context.close()

async def main():
    found = {}
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        for url in PORTAL_URLS:
            await inspect_page(browser, url, found)
        await browser.close()

    records = sorted(found.values(), key=lambda item: item["url"])
    with open(OUTPUT_JSON, "w", encoding="utf-8") as output:
        json.dump({
            "checked_at_utc": datetime.now(timezone.utc).isoformat(),
            "count": len(records),
            "streams": records,
        }, output, indent=2, ensure_ascii=False)

    with open(OUTPUT_M3U, "w", encoding="utf-8") as output:
        output.write("#EXTM3U\n")
        for index, item in enumerate(records, 1):
            host = urlparse(item["url"]).netloc
            output.write(
                f'#EXTINF:-1 group-title="Rangdhonu",'
                f'Rangdhonu Stream {index} ({host})\n'
            )
            output.write(item["url"] + "\n")

    print(f"Detected {len(records)} publicly exposed media URLs.")

if __name__ == "__main__":
    asyncio.run(main())
