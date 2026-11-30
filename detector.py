"""
Rangdhonu public stream URL detector.
Records media requests exposed during ordinary public browsing.
It does not bypass login, subscriptions, DRM, geo-blocks, or access controls.
"""
import asyncio
import json
import re
from datetime import datetime, timezone
from urllib.parse import urlparse
from playwright.async_api import async_playwright

PORTAL_URLS = [
    "https://livesports.rangdhonu.live/",
    "https://sonylivbd.indiansserials.com/",
    "https://willowtv.rangdhonu.live/",
    "https://primesports.indiansserials.com/",
    "https://sports.indiansserials.com/",
]
OUTPUT_M3U = "rangdhonu_playlist.m3u"
OUTPUT_JSON = "detected_streams.json"

MANIFEST_RE = re.compile(r"\.(?:m3u8|mpd)(?:$|[?#])", re.I)
SEGMENT_RE = re.compile(r"\.(?:mp4|m4v|webm|m4s|ts)(?:$|[?#])", re.I)
DASH_CENC_RE = re.compile(r"/dash/enc/|cenc_video", re.I)
SKIP_RE = re.compile(r"(google-analytics|doubleclick)", re.I)

def valid_url(url):
    try:
        p = urlparse(url)
        return p.scheme in ("http", "https") and bool(p.netloc)
    except Exception:
        return False

def classify(url, content_type=""):
    ctype = (content_type or "").lower()
    if not valid_url(url) or SKIP_RE.search(url):
        return None
    if MANIFEST_RE.search(url) or "mpegurl" in ctype or "dash+xml" in ctype:
        return "manifest"
    if SEGMENT_RE.search(url) or "video/mp4" in ctype or "video/webm" in ctype:
        return "encrypted_dash_segment" if DASH_CENC_RE.search(url) else "media_segment"
    return None

async def inspect_page(browser, url, found):
    context = await browser.new_context(
        viewport={"width": 1365, "height": 900},
        user_agent=("Mozilla/5.0 (X11; Linux x86_64) "
                    "AppleWebKit/537.36 Chrome/131.0 Safari/537.36")
    )
    page = await context.new_page()

    def save(url_value, status=None, content_type=""):
        kind = classify(url_value, content_type)
        if kind:
            found[url_value] = {
                "url": url_value,
                "kind": kind,
                "format": ("DASH" if kind == "manifest" and
                           (".mpd" in url_value.lower() or
                            "dash+xml" in (content_type or "").lower())
                           else "HLS" if kind == "manifest" else None),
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
        await page.wait_for_timeout(10000)
        print(f"Loaded page: {page.url}")
        print(f"Frames: {[frame.url for frame in page.frames]}")

        labels = re.compile(
            r"^(all|live|live now|upcoming|football|cricket|watch|play|"
            r"watch now|view|match|event|sony.?liv|willow|prime sports)$", re.I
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

        await page.wait_for_timeout(25000)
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
    manifests = [item for item in records if item["kind"] == "manifest"]
    segments = [item for item in records if item["kind"] != "manifest"]

    with open(OUTPUT_JSON, "w", encoding="utf-8") as output:
        json.dump({
            "checked_at_utc": datetime.now(timezone.utc).isoformat(),
            "manifest_count": len(manifests),
            "segment_count": len(segments),
            "streams": records,
        }, output, indent=2, ensure_ascii=False)

    # Only complete HLS/DASH manifests belong in an M3U playlist.
    # Individual MP4/CENC segments are diagnostic data, not playable entries.
    with open(OUTPUT_M3U, "w", encoding="utf-8") as output:
        output.write("#EXTM3U\n")
        for index, item in enumerate(manifests, 1):
            host = urlparse(item["url"]).netloc
            output.write(
                f'#EXTINF:-1 group-title="Rangdhonu",'
                f'Rangdhonu {item.get("format", "Stream")} {index} ({host})\n'
            )
            output.write(item["url"] + "\n")

    print(f"Detected {len(manifests)} public HLS/DASH manifests.")
    print(f"Observed {len(segments)} media segments (diagnostics only).")

if __name__ == "__main__":
    asyncio.run(main())
