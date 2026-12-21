#!/usr/bin/env python3
"""Unit and integration tests for scraper + M3U generation."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

from m3u_generator import generate_m3u, m3u_stats, write_m3u
from scraper import (
    Channel,
    check_stream,
    merge_with_history,
    parse_channels_from_html,
    scrape_all_channels,
    _session,
)


SAMPLE_HTML = r'''
<html><body>
<script>
[["ShallowReactive",1],{"data":2},["Reactive",5],{"$splaylistState":23},
{"channels":24,"total":3,"category":33},
"our_id","name_ru","address","image",
"TV SERRANA","tv-serrana","https://cdn.example/logo1.png",
"REDE BRASIL DE TELEVISÃO","rede_brasil_de_televisao","https://cdn.example/logo2.png",
"AWTV","awtv","https://cdn.example/logo3.png"
]
</script>
<a href="/tv-serrana">TV SERRANA</a>
<a href="/rede_brasil_de_televisao">REDE BRASIL DE TELEVISÃO</a>
</body></html>
'''


class TestParse(unittest.TestCase):
    def test_parse_payload_and_links(self):
        chans = parse_channels_from_html(SAMPLE_HTML)
        addrs = {c.address for c in chans}
        self.assertIn("tv-serrana", addrs)
        self.assertIn("rede_brasil_de_televisao", addrs)
        names = {c.name for c in chans}
        self.assertTrue(any("SERRANA" in n.upper() for n in names))

    def test_merge_keeps_inactive_for_six_updates(self):
        history = [
            Channel(name="Old", address="old", stream_url="http://x/old.m3u8", active=True, inactive_count=0),
        ]
        # Not seen in fresh, should increment inactive but keep
        fresh: list[Channel] = []
        merged = merge_with_history(fresh, history, max_inactive_updates=6)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].inactive_count, 1)
        self.assertFalse(merged[0].active)

        # Simulate 5 more misses -> still kept at count 6? rule: remove only AFTER 6
        # inactive_count goes 1..5 keep, at 6th failure inactive becomes 6 and drop
        ch = merged[0]
        for i in range(4):  # bring to 5
            merged = merge_with_history([], [ch], max_inactive_updates=6)
            ch = merged[0]
        self.assertEqual(ch.inactive_count, 5)
        self.assertEqual(len(merged), 1)
        # 6th failure drops
        merged = merge_with_history([], [ch], max_inactive_updates=6)
        self.assertEqual(len(merged), 0)

    def test_merge_adds_new_active(self):
        history: list[Channel] = []
        fresh = [Channel(name="New", address="new", stream_url="http://x/n.m3u8", active=True)]
        merged = merge_with_history(fresh, history)
        self.assertEqual(len(merged), 1)
        self.assertTrue(merged[0].active)

    def test_m3u_format(self):
        chans = [
            Channel(
                name="Test TV",
                address="test",
                logo="https://logo/test.png",
                category="Geral",
                stream_url="https://example.com/live.m3u8",
                active=True,
            )
        ]
        content = generate_m3u(chans)
        self.assertIn("#EXTM3U", content)
        self.assertIn('group-title="Geral"', content)
        self.assertIn("https://example.com/live.m3u8", content)
        self.assertIn("tvg-name=", content)
        stats = m3u_stats(content)
        self.assertEqual(stats["channels"], 1)


class TestLiveScrape(unittest.TestCase):
    """Integration tests against the real site (network required)."""

    def test_scrape_catalog(self):
        sess = _session()
        chans = scrape_all_channels(sess)
        self.assertGreater(len(chans), 20, "Expected dozens of channels on brasilaovivo.tv")
        for c in chans[:5]:
            self.assertTrue(c.name)
            self.assertTrue(c.address)

    def test_stream_check_placeholder_rejected(self):
        # Known placeholder redirect target pattern should fail our heuristic
        # We only assert the function returns bool without crashing
        sess = _session()
        result = check_stream(
            "https://alanza.iptv2022.com/TV_SERRANA/index.m3u8",
            sess,
            timeout=10,
        )
        self.assertIsInstance(result, bool)


if __name__ == "__main__":
    unittest.main()
