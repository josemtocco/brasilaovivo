#!/usr/bin/env python3
"""
Scraper for brasilaovivo.tv channel catalog.

The site is a Nuxt.js SPA (LimeHD / TechnetTV white-label). Channel metadata
(name, slug/address, logo) is embedded in the SSR devalue payload. Streams are
attempted via known CDN patterns used by the platform.
"""

from __future__ import annotations

import json
import unicodedata
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any
from urllib.parse import urljoin

import requests

BASE_URL = "https://brasilaovivo.tv"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

# Known stream CDN patterns used by LimeHD / iptv2022 family
STREAM_TEMPLATES = [
    "https://alanza.iptv2022.com/{slug_upper}/index.m3u8",
    "https://alanza.iptv2022.com/{slug}/index.m3u8",
    "https://alanza.iptv2022.com/{slug_us}/index.m3u8",
]


@dataclass
class Channel:
    name: str
    address: str  # slug used in site URLs
    logo: str = ""
    category: str = "Geral"
    stream_url: str = ""
    page_url: str = ""
    our_id: int | None = None
    active: bool = False
    inactive_count: int = 0  # consecutive failed checks
    last_checked: str = ""
    source: str = "brasilaovivo.tv"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Channel":
        known = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore
        return cls(**{k: v for k, v in data.items() if k in known})


def _session() -> requests.Session:
    s = requests.Session()
    s.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
            "Referer": BASE_URL + "/",
            "Origin": BASE_URL,
        }
    )
    return s


def _extract_payload_strings(html: str) -> list[str]:
    """Pull quoted strings from the Nuxt devalue payload script."""
    idx = html.find('[["ShallowReactive"')
    if idx < 0:
        idx = html.find("$splaylistState")
    if idx < 0:
        return []
    start = html.rfind("<script", 0, idx)
    end = html.find("</script>", idx)
    if start < 0 or end < 0:
        return []
    payload = html[start:end]
    raw = re.findall(r'"((?:[^"\\]|\\.)*)"', payload)

    def unesc(s: str) -> str:
        # Decode only JSON-style escapes (\uXXXX, \\, \n, ...), keep UTF-8 intact
        try:
            return json.loads('"' + s.replace('"', '\\"') + '"')
        except Exception:
            return s.replace('\\/', '/').replace('\\n', '\n')

    return [unesc(s) for s in raw]


def _is_slug(s: str) -> bool:
    return bool(re.match(r"^[a-z0-9]+(?:[_-][a-z0-9]+)*$", s)) and 3 < len(s) < 60


def _is_channel_name(s: str) -> bool:
    if not s or len(s) < 2 or s.startswith("http"):
        return False
    meta = {
        "TV Digital",
        "lime",
        "sdk",
        "url",
        "title",
        "h1",
        "true",
        "false",
        "data",
        "state",
        "path",
        "theme",
        "header",
        "green",
        "channels",
        "total",
        "category",
        "our_id",
        "name_ru",
        "address",
        "image",
        "public",
        "ShallowReactive",
        "serverRendered",
        "additionalsPage",
        "COOKIE",
        "hasEpg",
        "current",
        "mediaBanner",
        "promo",
        "demo_stream",
    }
    if s in meta:
        return False
    # Prefer names with letters and some uppercase / accents / spaces
    if not re.search(r"[A-Za-zÀ-ÿ]", s):
        return False
    return True


def parse_channels_from_html(html: str) -> list[Channel]:
    """Parse channel list from homepage SSR payload."""
    strings = _extract_payload_strings(html)
    if not strings:
        # Fallback: collect links from rendered HTML
        return _parse_channels_from_links(html)

    channels: list[Channel] = []
    seen: set[str] = set()

    # Real channel records look like: NAME, slug, http(s) logo, ...
    for i, s in enumerate(strings):
        if not _is_slug(s) or i == 0:
            continue
        prev = strings[i - 1]
        if not _is_channel_name(prev):
            continue
        if s in seen:
            continue
        if s in {"data", "path", "theme", "green", "current", "nuxt-app", "true", "false"}:
            continue
        # Require a logo URL right after the slug (filters field-name noise)
        if i + 1 >= len(strings) or not strings[i + 1].startswith("http"):
            continue
        logo = strings[i + 1]
        # Skip if "name" looks like a schema key
        if prev.lower() in {
            "our_id", "name_ru", "address", "image", "public", "number",
            "category", "channels", "total", "owner", "language", "title",
            "pack", "categories", "available", "sdk", "url", "lime",
        }:
            continue
        if not any(c.isalpha() for c in prev):
            continue
        if prev.endswith("PageLink") or prev.endswith("Link") or prev in {"cookiePageLink", "policyLink", "contactsPageLink"}:
            continue
        seen.add(s)
        channels.append(
            Channel(
                name=prev.strip(),
                address=s,
                logo=logo,
                category="Geral",
                page_url=urljoin(BASE_URL + "/", s),
            )
        )

    # Also merge any <a href="/slug"> from the HTML body
    for ch in _parse_channels_from_links(html):
        if ch.address not in seen:
            seen.add(ch.address)
            channels.append(ch)

    return channels


def _parse_channels_from_links(html: str) -> list[Channel]:
    """Fallback: extract channel cards/links from HTML."""
    channels: list[Channel] = []
    seen: set[str] = set()
    # href="/slug" or full URL
    for m in re.finditer(
        r'href="(?:https://brasilaovivo\.tv)?/([a-z0-9][a-z0-9_-]{2,50})"[^>]*>\s*([^<]{2,80})',
        html,
        re.I,
    ):
        slug, name = m.group(1), re.sub(r"\s+", " ", m.group(2)).strip()
        if slug in seen or slug in {"", "favicon.ico"}:
            continue
        if not _is_channel_name(name):
            continue
        if "Link" in name or name.lower().startswith("cookie"):
            continue
        seen.add(slug)
        channels.append(
            Channel(
                name=name.split("\n")[0].strip(),
                address=slug,
                category="Geral",
                page_url=urljoin(BASE_URL + "/", slug),
            )
        )
    return channels


def guess_stream_urls(channel: Channel) -> list[str]:
    """Build candidate stream URLs from known CDN patterns."""
    slug = channel.address
    slug_upper = slug.upper().replace("-", "_")
    slug_us = slug.replace("-", "_")
    urls = []
    for tpl in STREAM_TEMPLATES:
        urls.append(
            tpl.format(slug=slug, slug_upper=slug_upper, slug_us=slug_us)
        )
    return list(dict.fromkeys(urls))  # unique, preserve order


def check_stream(url: str, session: requests.Session | None = None, timeout: float = 8.0) -> bool:
    """
    Return True if the URL looks like a playable HLS playlist (not a banner stub).
    """
    sess = session or _session()
    try:
        r = sess.get(
            url,
            timeout=timeout,
            allow_redirects=True,
            headers={
                "X-LHD-Agent": "web",
                "Accept": "application/vnd.apple.mpegurl,application/x-mpegURL,*/*",
            },
        )
        if r.status_code != 200:
            return False
        text = r.text[:4000]
        if "#EXTM3U" not in text:
            return False
        # Platform serves a low-fps banner when the real stream is gated
        if "banner_update" in r.url or "banner_update" in text:
            return False
        if "FRAME-RATE=4.000" in text and "BANDWIDTH=50000" in text:
            # typical placeholder fingerprint observed on this CDN
            return False
        # Accept real playlists (master or media)
        if "#EXT-X-STREAM-INF" in text or "#EXTINF" in text or "#EXT-X-TARGETDURATION" in text:
            return True
        return False
    except requests.RequestException:
        return False


def scrape_all_channels(session: requests.Session | None = None) -> list[Channel]:
    """Fetch homepage and extract every channel listed."""
    sess = session or _session()
    resp = sess.get(BASE_URL + "/", timeout=30)
    resp.raise_for_status()
    channels = parse_channels_from_html(resp.text)

    # Site claims pagination / "load more" on some skins; try a few extra paths
    extra_paths = ["/all", "/canais", "/channels"]
    seen = {c.address for c in channels}
    for path in extra_paths:
        try:
            r = sess.get(urljoin(BASE_URL, path), timeout=20)
            if r.status_code != 200:
                continue
            for ch in parse_channels_from_html(r.text):
                if ch.address not in seen:
                    seen.add(ch.address)
                    channels.append(ch)
            time.sleep(0.4)
        except requests.RequestException:
            continue

    return channels



def normalize_name(name: str) -> str:
    """Normalize channel name for fuzzy matching."""
    s = unicodedata.normalize("NFKD", name or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.upper()
    s = re.sub(r"[^A-Z0-9]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    # drop common quality suffixes
    s = re.sub(r"\b(HD|SD|FHD|4K|1080P|720P|480P)\b", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def parse_public_m3u(text: str) -> list[dict]:
    """Parse a simple extended M3U into {name, logo, group, url}."""
    items: list[dict] = []
    name, logo, group = "", "", "Geral"
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#EXTINF"):
            logo_m = re.search(r'tvg-logo="([^"]*)"', line)
            group_m = re.search(r'group-title="([^"]*)"', line)
            logo = logo_m.group(1) if logo_m else ""
            group = (group_m.group(1).split(";")[0] if group_m else "Geral") or "Geral"
            # name after last comma
            if "," in line:
                name = line.split(",", 1)[1].strip()
            else:
                name = ""
        elif line and not line.startswith("#"):
            if name:
                items.append(
                    {
                        "name": name,
                        "logo": logo,
                        "group": group,
                        "url": line,
                        "norm": normalize_name(name),
                    }
                )
            name, logo, group = "", "", "Geral"
    return items


def load_public_brazil_streams(session: requests.Session | None = None) -> list[dict]:
    """Load public Brazil playlists used to fill missing streams."""
    sess = session or _session()
    urls = [
        "https://iptv-org.github.io/iptv/countries/br.m3u",
        "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/br.m3u",
    ]
    all_items: list[dict] = []
    seen_urls: set[str] = set()
    for u in urls:
        try:
            r = sess.get(u, timeout=30)
            if r.status_code != 200:
                continue
            for it in parse_public_m3u(r.text):
                if it["url"] in seen_urls:
                    continue
                seen_urls.add(it["url"])
                all_items.append(it)
        except requests.RequestException:
            continue
    return all_items


def match_public_stream(channel: Channel, public: list[dict]) -> dict | None:
    """Best public stream match for a catalog channel name."""
    norm = normalize_name(channel.name)
    if not norm:
        return None
    # exact
    for it in public:
        if it["norm"] == norm:
            return it
    # contains either way (avoid very short names)
    if len(norm) >= 5:
        for it in public:
            if norm in it["norm"] or it["norm"] in norm:
                return it
    # token overlap
    tokens = set(norm.split())
    best = None
    best_score = 0
    for it in public:
        t2 = set(it["norm"].split())
        if not tokens or not t2:
            continue
        score = len(tokens & t2)
        if score >= 2 and score > best_score:
            best_score = score
            best = it
    return best


def resolve_streams(
    channels: list[Channel],
    session: requests.Session | None = None,
    max_workers_serial_delay: float = 0.12,
    keep_unverified: bool = True,
    use_public_fallback: bool = True,
) -> list[Channel]:
    """
    Resolve stream URLs:
    1) Try site CDN candidates and validate.
    2) Match public Brazil IPTV lists by channel name.
    3) If keep_unverified, still keep first CDN candidate so M3U is not empty.
    """
    sess = session or _session()
    public = load_public_brazil_streams(sess) if use_public_fallback else []
    print(f"    Public BR streams loaded: {len(public)}")

    for ch in channels:
        found = ""
        verified = False
        source = ""

        # 1) public name match first (reliable open streams)
        if public:
            hit = match_public_stream(ch, public)
            if hit:
                found = hit["url"]
                source = "iptv-org"
                verified = True
                if not ch.logo and hit.get("logo"):
                    ch.logo = hit["logo"]
                if hit.get("group") and (not ch.category or ch.category == "Geral"):
                    ch.category = hit["group"].split(";")[0].strip() or "Geral"

        # 2) site CDN — only probe when no public match
        candidates = guess_stream_urls(ch)
        if not found:
            if keep_unverified:
                # do not hammer CDN; keep first guess
                found = candidates[0] if candidates else ""
                verified = False
                source = "brasilaovivo-cdn-guess"
            else:
                for url in candidates:
                    if check_stream(url, sess):
                        found = url
                        verified = True
                        source = "brasilaovivo-cdn"
                        break
                    time.sleep(max_workers_serial_delay)

        ch.stream_url = found
        # iptv-org matches count as active; CDN guesses stay inactive but keep URL
        ch.active = bool(found) and (source.startswith("iptv-org") or verified)
        ch.last_checked = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        setattr(ch, "stream_source", source)

    return channels



def merge_with_history(
    fresh: list[Channel],
    history: list[Channel],
    max_inactive_updates: int = 6,
) -> list[Channel]:
    """
    Keep active channels, drop inactive only after `max_inactive_updates`
    consecutive failures, and append newly discovered channels.
    """
    by_addr = {c.address: c for c in history}
    result: list[Channel] = []
    seen_fresh: set[str] = set()

    for ch in fresh:
        seen_fresh.add(ch.address)
        old = by_addr.get(ch.address)
        if ch.active:
            ch.inactive_count = 0
            if old and old.stream_url and not ch.stream_url:
                ch.stream_url = old.stream_url
            result.append(ch)
        else:
            if old:
                inactive = old.inactive_count + 1
                if inactive < max_inactive_updates:
                    # Keep previous stream URL while in grace period
                    kept = Channel(
                        name=ch.name or old.name,
                        address=ch.address,
                        logo=ch.logo or old.logo,
                        category=ch.category or old.category,
                        stream_url=old.stream_url,
                        page_url=ch.page_url or old.page_url,
                        our_id=ch.our_id or old.our_id,
                        active=False,
                        inactive_count=inactive,
                        last_checked=ch.last_checked,
                    )
                    result.append(kept)
                # else: drop after 6 failures
            else:
                # Brand-new: keep in state for catalog continuity (M3U still needs stream_url)
                result.append(ch)

    # Preserve history entries not seen this run (site glitch) with +1 inactive
    for addr, old in by_addr.items():
        if addr in seen_fresh:
            continue
        inactive = old.inactive_count + 1
        if inactive < max_inactive_updates and old.stream_url:
            old.inactive_count = inactive
            old.active = False
            old.last_checked = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            result.append(old)

    # Stable sort: active first, then by name
    result.sort(key=lambda c: (0 if c.active else 1, c.name.lower()))
    return result


if __name__ == "__main__":
    sess = _session()
    print("Scraping brasilaovivo.tv ...")
    chans = scrape_all_channels(sess)
    print(f"Found {len(chans)} channels")
    for c in chans[:10]:
        print(f"  - {c.name} ({c.address})")
    print("...")
