"""
Detects stream manifest requests made by the public Rangdhonu page.
This does not bypass subscriptions, DRM, login, geo-restrictions, or tokens.
Only URLs exposed to an ordinary unauthenticated browser session are recorded.
"""
import asyncio
import json
import re
from datetime import datetime, timezone
from urllib.parse import urlparse
from playwright.async_api import async_playwright

START_URL = "https://livesports.rangdhonu.live/"
OUTPUT_M3U = "rangdhonu_playlist.m3u"
OUTPUT_JSON = "detected_streams.json"

# HLS/DASH and common direct media extensions. Exclude segments and trackers.
MANIFEST_RE = re.compile(
    r"\.(m3u8|mpd)(?:$|[?#])|"
    r"\.(mp4|m4v|webm)(?:$|[?#])",
    re.I,
)

def is_candidate(url: str) -> bool:
    try:
        p = urlparse(url)
        if p.scheme not in ("http", "https") or not p.netloc:
            return False
        low = url.lower()
        if any(x in low for x in ("google-analytics", "doubleclick", "segment", ".ts?")):
            return False
        return bool(MANIFEST_RE.search(url))
    except Exception:
        return False

async def main():
    found = {}
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1365, "height": 900},
            user_agent=("Mozilla/5.0 (X11; Linux x86_64) "
                        "AppleWebKit/537.36 Chrome/131.0 Safari/537.36")
        )
        page = await context.new_page()

        def on_response(response):
            url = response.url
            if is_candidate(url):
                # Keep only successful/partial responses; do not fetch or replay them.
                if response.status in (200, 206, 301, 302, 304):
                    found[url] = {
                        "url": url,
                        "status": response.status,
                        "content_type": response.headers.get("content-type", ""),
                        "source_page": page.url,
                    }

        page.on("response", on_response)

        try:
            await page.goto(START_URL, wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_timeout(15000)

            # Interact only with visible controls labelled as ordinary sports filters.
            # No credential entry, purchase, premium unlock, or DRM handling.
            for label in ("All", "Live", "Upcoming", "Completed",
                          "Football", "Cricket"):
                try:
                    control = page.get_by_text(label, exact=True).first
                    if await control.is_visible(timeout=1500):
                        await control.click(timeout=2500)
                        await page.wait_for_timeout(2500)
                except Exception:
                    pass

            # Observe the page for any automatically loaded public manifests.
            await page.wait_for_timeout(10000)
        except Exception as exc:
            print(f"Page load/interaction warning: {exc}")
        finally:
            await browser.close()

    records = sorted(found.values(), key=lambda x: x["url"])
    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump({
            "source": START_URL,
            "checked_at_utc": datetime.now(timezone.utc).isoformat(),
            "count": len(records),
            "streams": records,
        }, f, indent=2, ensure_ascii=False)

    with open(OUTPUT_M3U, "w", encoding="utf-8") as f:
        f.write("#EXTM3U\n")
        for i, item in enumerate(records, 1):
            host = urlparse(item["url"]).netloc
            extinf_name = f"Rangdhonu Stream {i} ({host})"
            f.write(f'#EXTINF:-1 group-title="Rangdhonu",{extinf_name}\n')
            f.write(item["url"] + "\n")

    print(f"Detected {len(records)} publicly exposed media URLs.")

if __name__ == "__main__":
    asyncio.run(main())
