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

SOURCE_NAMES = {
    "livesports.rangdhonu.live": "Rangdhonu Live Sports",
    "sonylivbd.indiansserials.com": "SonyLIV",
    "willowtv.rangdhonu.live": "Willow TV",
    "primesports.indiansserials.com": "Prime Sports",
    "sports.indiansserials.com": "Sports",
}

def extract_match_metadata(page):
    """Read publicly rendered event cards and schedules from the page DOM."""
    script = r"""() => {
      const clean = s => (s || '').replace(/\s+/g, ' ').trim();
      const title = clean(document.querySelector('meta[property="og:title"]')?.content || document.title);
      const selectors = 'article, li, [class*="match" i], [class*="event" i], [class*="fixture" i], [class*="game" i], [class*="schedule" i], [class*="card" i]';
      const nodes = [...document.querySelectorAll(selectors)];
      const candidates = nodes.map(n => clean(n.innerText || n.textContent))
        .filter(s => s && s.length >= 8 && s.length <= 260);
      const lines = (document.body?.innerText || '').split(/\n+/).map(clean)
        .filter(s => s && s.length >= 5 && s.length <= 160);
      const all = [...new Set([...candidates, ...lines])];
      const events = [];
      for (const raw of all) {
        if (!/\b(vs\.?|versus|v)\b/i.test(raw)) continue;
        if (/cookie|privacy|terms|sign in|subscribe/i.test(raw)) continue;
        const status = /\blive\b|\bnow playing\b|\bin progress\b/i.test(raw) ? 'LIVE' :
          /\b(upcoming|scheduled|starts? in|tomorrow)\b/i.test(raw) ? 'SCHEDULED' : 'UNKNOWN';
        events.push({match_name: raw, status, raw_text: raw});
      }
      return {title, events: events.slice(0, 80)};
    }""";
    try:
        return page.evaluate(script)
    except Exception:
        return {"title": None, "events": []}

def source_name(url):
    host = (urlparse(url).hostname or "").lower()
    return SOURCE_NAMES.get(host, host or "Unknown stream")

# Manifest observed from the user's ordinary Prime Sports browser session.
# Kept in reports across scheduled scans; this is encrypted DASH, not a
# directly playable clear HLS/M3U entry.
KNOWN_STREAMS = [
    {
        "url": "https://hls-ott.bia-cf.live.pv-cdn.net/pdx-nitro/live/clients/dash/enc/5qz8wmdome/out/v1/b9323e853dce427eac214b77bd48a204/cenc.mpd",
        "kind": "encrypted_dash_manifest",
        "format": "DASH",
        "drm": "CENC",
        "status": None,
        "content_type": "application/dash+xml (observed URL)",
        "source_page": "https://primesports.indiansserials.com/",
        "stream_name": "Prime Sports",
        "page_title": None,
        "detection_source": "user_browser_capture",
    }
]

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
        if DASH_CENC_RE.search(url) or re.search(r"/cenc\.mpd(?:$|[?#])", url, re.I):
            return "encrypted_dash_manifest"
        return "manifest"
    if SEGMENT_RE.search(url) or "video/mp4" in ctype or "video/webm" in ctype:
        return "encrypted_dash_segment" if DASH_CENC_RE.search(url) else "media_segment"
    return None

async def inspect_page(browser, url, found, events):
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
                "format": ("DASH" if kind in ("manifest", "encrypted_dash_manifest") and
                           (".mpd" in url_value.lower() or
                            "dash+xml" in (content_type or "").lower())
                           else "HLS" if kind == "manifest" else None),
                "drm": "CENC" if kind == "encrypted_dash_manifest" else None,
                "status": status,
                "content_type": content_type,
                "source_page": page.url,
                "stream_name": source_name(page.url),
                "page_title": None,
                "detection_source": "automated_browser_observation",
                "_observed_this_run": True,
            }

    page.on("request", lambda req: save(req.url))
    page.on("response", lambda res: save(
        res.url, res.status, res.headers.get("content-type", "")
    ))

    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(10000)
        print(f"Loaded page: {page.url}", flush=True)
        match_meta = await extract_match_metadata(page)
        print(f"Page event metadata: {match_meta}", flush=True)
        for ev in match_meta.get("events", []):
            events.append({"stream_name": source_name(page.url), "source_page": page.url, **ev})
        for entry in found.values():
            if entry.get("source_page") == page.url:
                entry["page_title"] = match_meta.get("title")
        print(f"Frames: {[frame.url for frame in page.frames]}", flush=True)

        # Landing pages often render each running event as a large card whose
        # accessible text includes the event title plus "WATCH LIVE". The old
        # exact-label matcher skipped these cards, so the player never opened.
        live_control = re.compile(r"\b(watch\s*live|watch\s*now|play\s*live|live\s*now)\b", re.I)
        controls = page.locator("a, button, [role='button']")
        total = min(await controls.count(), 100)
        opened = 0
        for index in range(total):
            if opened >= 8:
                break
            try:
                item = controls.nth(index)
                if not await item.is_visible(timeout=300):
                    continue
                label = re.sub(r"\s+", " ", (await item.inner_text(timeout=500)).strip())
                if not label or len(label) > 220 or not live_control.search(label):
                    continue

                # Associate any manifest observed after this click with the
                # visible event card, without extracting protected player data.
                card_text = await item.evaluate("""el => {
                  const card = el.closest('article, li, [class*="card" i], [class*="event" i], [class*="match" i]');
                  return (card?.innerText || el.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 240);
                }""")
                print(f"Opening public live event control: {card_text or label}", flush=True)
                await item.click(timeout=2500, no_wait_after=True)
                opened += 1
                await page.wait_for_timeout(5000)
                print(f"Observed after live control {opened}: {page.url}; frames: {[frame.url for frame in page.frames]}", flush=True)

                # Prime Sports opens a player modal over the event cards.
                # Close that public UI modal before trying the next event button,
                # otherwise the video overlay intercepts the next click.
                try:
                    closed = await page.evaluate("""() => {
                      const selectors = [
                        '.modal.active [aria-label="Close"]',
                        '.modal.active .btn-close',
                        '.modal.active .close',
                        '.modal.active [data-dismiss="modal"]',
                        '.modal.active button[class*="close" i]',
                        '[role="dialog"] [aria-label="Close"]'
                      ];
                      for (const selector of selectors) {
                        const el = document.querySelector(selector);
                        if (el && el.getClientRects().length) {
                          el.click();
                          return selector;
                        }
                      }
                      return null;
                    }""")
                    if closed:
                        print(f"Closed live player modal using {closed}", flush=True)
                    else:
                        await page.keyboard.press("Escape")
                        print("Sent Escape to dismiss live player overlay", flush=True)
                    await page.wait_for_timeout(1000)
                except Exception as close_exc:
                    print(f"Could not dismiss player modal: {close_exc}", flush=True)
            except Exception as exc:
                print(f"Skipping live control {index}: {exc}", flush=True)
                continue

        # Allow player bootstrap/network requests to settle after opening cards.
        await page.wait_for_timeout(8000)
        # Re-check after the player and live-event widgets have had time to render.
        match_meta = await extract_match_metadata(page)
        print(f"Final page event metadata: {match_meta}", flush=True)
        for ev in match_meta.get("events", []):
            events.append({"stream_name": source_name(page.url), "source_page": page.url, **ev})
        for entry in found.values():
            if entry.get("source_page") == page.url:
                entry["page_title"] = match_meta.get("title") or entry.get("page_title")
        print(f"Finished page: {page.url}; frames: {[frame.url for frame in page.frames]}", flush=True)
    except Exception as exc:
        print(f"Warning inspecting {url}: {exc}")
    finally:
        await context.close()

async def main():
    # Preserve first/last-seen history from the previous report.
    previous = {}
    try:
        with open(OUTPUT_JSON, "r", encoding="utf-8") as source:
            previous_report = json.load(source)
        previous = {
            item["url"]: item
            for item in previous_report.get("streams", [])
            if item.get("url")
        }
    except (OSError, json.JSONDecodeError):
        pass

    found = {}
    events = []
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        for index, url in enumerate(PORTAL_URLS, 1):
            print(f"[{index}/{len(PORTAL_URLS)}] Starting portal scan: {url}", flush=True)
            await inspect_page(browser, url, found, events)
            print(f"[{index}/{len(PORTAL_URLS)}] Finished portal scan: {url}", flush=True)
        await browser.close()

    # Deduplicate event cards by provider + normalized visible match text.
    unique_events = {}
    for event in events:
        key = (event["stream_name"], re.sub(r"\s+", " ", event["match_name"]).lower())
        unique_events[key] = event
    events = sorted(unique_events.values(), key=lambda e: (e["stream_name"], e["match_name"]))

    for item in KNOWN_STREAMS:
        found.setdefault(item["url"], item)

    # Backfill readable names for older retained records.
    for item in found.values():
        item.setdefault("stream_name", source_name(item.get("source_page", "")))
        item.setdefault("page_title", None)
        item.setdefault("match_name", None)

    checked_at = datetime.now(timezone.utc).isoformat()
    records = []
    for item in found.values():
        old = previous.get(item["url"], {})
        observed = item.pop("_observed_this_run", False)
        item["first_seen_utc"] = old.get("first_seen_utc") or old.get("last_seen_utc") or checked_at
        if observed:
            item["last_seen_utc"] = checked_at
            item["detection_count"] = int(old.get("detection_count", 0)) + 1
        else:
            # Retained user-captured entries are not counted as newly observed.
            item["last_seen_utc"] = old.get("last_seen_utc") or item["first_seen_utc"]
            item["detection_count"] = int(old.get("detection_count", 1))
            item["detection_source"] = old.get("detection_source", item.get("detection_source", "user_browser_capture"))
        records.append(item)

    records = sorted(records, key=lambda item: item["url"])
    manifests = [item for item in records if item["kind"] == "manifest"]
    encrypted_manifests = [
        item for item in records if item["kind"] == "encrypted_dash_manifest"
    ]
    segments = [
        item for item in records
        if item["kind"] in ("media_segment", "encrypted_dash_segment")
    ]

    with open(OUTPUT_JSON, "w", encoding="utf-8") as output:
        json.dump({
            "checked_at_utc": checked_at,
            "manifest_count": len(manifests),
            "encrypted_dash_manifest_count": len(encrypted_manifests),
            "segment_count": len(segments),
            "event_count": len(events),
            "events": events,
            "streams": records,
        }, output, indent=2, ensure_ascii=False)

    # Only non-encrypted HLS/DASH manifests belong in this simple M3U.
    # CENC manifests and individual media segments remain diagnostics in JSON.
    with open(OUTPUT_M3U, "w", encoding="utf-8") as output:
        output.write("#EXTM3U\n")
        for index, item in enumerate(manifests, 1):
            host = urlparse(item["url"]).netloc
            output.write(
                f'#EXTINF:-1 group-title="Rangdhonu",'
                f'Rangdhonu {item.get("format", "Stream")} {index} ({host})\n'
            )
            output.write(item["url"] + "\n")

    print(f"Detected {len(manifests)} non-encrypted public HLS/DASH manifests.")
    print(f"Recorded {len(encrypted_manifests)} encrypted DASH manifests (JSON only).")
    print(f"Observed {len(segments)} media segments (diagnostics only).")

if __name__ == "__main__":
    asyncio.run(main())
