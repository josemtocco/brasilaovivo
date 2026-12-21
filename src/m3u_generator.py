#!/usr/bin/env python3
"""Generate SS IPTV optimized M3U playlists from Channel objects."""

from __future__ import annotations

from pathlib import Path

from scraper import Channel

# SS IPTV works best with:
# - #EXTM3U header
# - #EXTINF with tvg-name, tvg-logo, group-title
# - UTF-8
# - one URL per channel
# - stable order within groups


def generate_m3u(
    channels: list[Channel],
    playlist_name: str = "BrasilAoVivo",
    include_inactive: bool = True,
    only_verified: bool = False,
) -> str:
    """
    include_inactive: keep channels that failed live check but still have a URL
    only_verified: if True, only active (validated) streams
    """
    lines: list[str] = [
        "#EXTM3U",
        f'#PLAYLIST:{playlist_name}',
    ]

    # Group by category for cleaner SS IPTV folders
    by_cat: dict[str, list[Channel]] = {}
    for ch in channels:
        if not ch.stream_url:
            continue
        if only_verified and not ch.active:
            continue
        if not ch.active and not include_inactive:
            continue
        by_cat.setdefault(ch.category or "Geral", []).append(ch)

    for cat in sorted(by_cat.keys()):
        for ch in sorted(by_cat[cat], key=lambda c: c.name.lower()):
            logo = ch.logo or ""
            # Escape commas in display name for EXTINF
            display = ch.name.replace(",", " ")
            attrs = [
                f'tvg-name="{display}"',
                f'tvg-logo="{logo}"' if logo else "",
                f'group-title="{cat}"',
            ]
            attr_str = " ".join(a for a in attrs if a)
            lines.append(f"#EXTINF:-1 {attr_str},{display}")
            lines.append(ch.stream_url)

    return "\n".join(lines) + "\n"


def write_m3u(path: str | Path, channels: list[Channel], **kwargs) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = generate_m3u(channels, **kwargs)
    path.write_text(content, encoding="utf-8")
    return path


def m3u_stats(content: str) -> dict:
    lines = content.splitlines()
    urls = [l for l in lines if l and not l.startswith("#")]
    groups = set()
    for l in lines:
        if "group-title=" in l:
            m = __import__("re").search(r'group-title="([^"]*)"', l)
            if m:
                groups.add(m.group(1))
    return {"channels": len(urls), "groups": sorted(groups), "bytes": len(content.encode())}
