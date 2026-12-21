#!/usr/bin/env python3
"""
Main updater: scrape brasilaovivo.tv, merge with history (6-update grace),
write M3U + state JSON.

Usage:
  python src/update.py
  python src/update.py --skip-stream-check   # faster, only catalog
  python src/update.py --max-channels 20     # for local tests
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = Path(__file__).resolve().parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from m3u_generator import generate_m3u, m3u_stats, write_m3u
from scraper import (
    Channel,
    merge_with_history,
    resolve_streams,
    scrape_all_channels,
    _session,
)

MAX_INACTIVE = 6


def load_history(state_file: Path) -> list[Channel]:
    if not state_file.exists():
        return []
    try:
        raw = json.loads(state_file.read_text(encoding="utf-8"))
        items = raw if isinstance(raw, list) else raw.get("channels", [])
        return [Channel.from_dict(x) for x in items]
    except (json.JSONDecodeError, TypeError, KeyError) as e:
        print(f"Warning: could not load history ({e}), starting fresh")
        return []


def save_state(channels: list[Channel], state_file: Path, data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "count": len(channels),
        "active": sum(1 for c in channels if c.active),
        "channels": [c.to_dict() for c in channels],
    }
    state_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Update BrasilAoVivo M3U playlist")
    parser.add_argument("--skip-stream-check", action="store_true", help="Only scrape catalog")
    parser.add_argument("--max-channels", type=int, default=0, help="Limit channels (test)")
    parser.add_argument("--max-inactive", type=int, default=MAX_INACTIVE)
    parser.add_argument("--output-dir", type=str, default=str(ROOT / "data"))
    args = parser.parse_args()

    data_dir = Path(args.output_dir)
    state_file = data_dir / "channels_state.json"
    m3u_file = data_dir / "brasilaovivo.m3u"
    m3u_all_file = data_dir / "brasilaovivo_with_inactive.m3u"

    sess = _session()
    print("==> Scraping channel catalog from brasilaovivo.tv")
    fresh = scrape_all_channels(sess)
    print(f"    Catalog size: {len(fresh)}")

    if args.max_channels > 0:
        fresh = fresh[: args.max_channels]
        print(f"    Limited to {len(fresh)} for this run")

    if not args.skip_stream_check:
        print("==> Resolving / validating stream URLs (this may take a while)")
        resolve_streams(fresh, sess, keep_unverified=True, use_public_fallback=True)
        active_n = sum(1 for c in fresh if c.active)
        print(f"    Streams OK: {active_n}/{len(fresh)}")
    else:
        print("==> Skipping stream checks")
        for c in fresh:
            c.active = False

    history = load_history(state_file)
    print(f"==> History entries: {len(history)}")
    merged = merge_with_history(fresh, history, max_inactive_updates=args.max_inactive)
    print(f"    After merge: {len(merged)} (active={sum(1 for c in merged if c.active)})")

    save_state(merged, state_file, data_dir)
    print(f"==> State saved: {state_file}")

    catalog_file = data_dir / "catalog.json"
    catalog_file.write_text(
        json.dumps(
            {
                "source": "https://brasilaovivo.tv/",
                "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "count": len(fresh),
                "channels": [
                    {
                        "name": c.name,
                        "address": c.address,
                        "logo": c.logo,
                        "category": c.category,
                        "page_url": c.page_url,
                    }
                    for c in fresh
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"==> Catalog snapshot: {catalog_file} ({len(fresh)} channels)")

    # Main list: all channels with any stream URL (verified + best-effort)
    write_m3u(m3u_file, merged, playlist_name="BrasilAoVivo", include_inactive=True, only_verified=False)
    stats = m3u_stats(generate_m3u(merged, include_inactive=True, only_verified=False))
    print(f"==> M3U (completa): {m3u_file} — {stats}")

    # Strict verified-only list
    m3u_verified = data_dir / "brasilaovivo_verified.m3u"
    write_m3u(m3u_verified, merged, playlist_name="BrasilAoVivo Verified", include_inactive=False, only_verified=True)
    stats_v = m3u_stats(generate_m3u(merged, include_inactive=False, only_verified=True))
    print(f"==> M3U (somente validados): {m3u_verified} — {stats_v}")

    write_m3u(m3u_all_file, merged, playlist_name="BrasilAoVivo (grace)", include_inactive=True, only_verified=False)
    print(f"==> M3U (grace): {m3u_all_file}")

    print("\n--- Summary ---")
    print(f"Total tracked: {len(merged)}")
    print(f"Active:        {sum(1 for c in merged if c.active)}")
    print(f"In grace:      {sum(1 for c in merged if not c.active)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
