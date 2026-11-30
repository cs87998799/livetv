# Rangdhonu Auto M3U Detector

GitHub Actions project that periodically opens the public Rangdhonu page and records
stream manifest/media URLs that the page exposes to a normal browser session.

## Outputs
- `rangdhonu_playlist.m3u`
- `detected_streams.json`

## Setup
1. Create a **new, empty, public or private GitHub repository** (e.g. `rangdhonu-auto-m3u`).
2. Upload the files and folders from this project, preserving their paths.
3. Open **Actions** in the repository and enable workflows if GitHub asks.
4. Run **Rangdhonu Auto Stream Detector** once with **Run workflow**.
5. The workflow then runs every 30 minutes.

Raw playlist URL:
`https://raw.githubusercontent.com/YOUR-USERNAME/YOUR-REPOSITORY/main/rangdhonu_playlist.m3u`

## Scope and limitations
This project only observes requests made by the ordinary public page. It does not log in,
purchase subscriptions, defeat DRM, bypass geo-restrictions, extract protected keys, or
reuse private credentials. Premium/authenticated streams may not be detected. A URL being
listed does not guarantee it will play in every IPTV app; some streams require headers,
cookies, expiring tokens, or a supported DRM system.
