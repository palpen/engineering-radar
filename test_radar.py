import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import radar


NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
SOURCE = {"id": "demo", "name": "Demo Blog", "site": "https://example.org/", "feed": "https://example.org/feed"}
RSS = b"""<rss version="2.0"><channel>
<item><title>Ranking &amp; retrieval</title><link>https://example.org/rank?utm_source=feed</link>
<pubDate>Fri, 04 Dec 2026 09:00:00 GMT</pubDate><description><![CDATA[<b>Latency</b>]]></description></item>
<item><title>Unsafe</title><link>http://example.org/plain</link>
<pubDate>Fri, 04 Dec 2026 09:00:00 GMT</pubDate></item>
<item><title>Undated</title><link>https://example.org/undated</link></item>
</channel></rss>"""
ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>LLM evaluation</title><link href="/self" rel="self"/><link href="/eval"/>
<published>2026-12-03T19:00:00Z</published><updated>2026-12-04T19:00:00Z</updated></entry>
</feed>"""


class RadarTest(unittest.TestCase):
    def test_rss_date_url_and_topic_ranking(self):
        result = list(radar.parse_feed(RSS, SOURCE))
        self.assertEqual(len(result), 1)
        entry = result[0]
        self.assertEqual(entry.url, "https://example.org/rank")
        self.assertEqual(entry.title, "Ranking & retrieval")
        self.assertEqual(entry.score, 9)

    def test_atom_prefers_publication_and_alternate(self):
        entry, = radar.parse_feed(ATOM, SOURCE)
        self.assertEqual(entry.url, "https://example.org/eval")
        self.assertEqual(entry.date.day, 3)

    def test_deduplication_age_and_limit(self):
        r, = radar.parse_feed(RSS, SOURCE)
        a, = radar.parse_feed(ATOM, SOURCE)
        kw = dict(now=NOW, days=14, limit=5)
        self.assertEqual(radar.select([a, r, r], seen=[], **kw), [a, r])
        self.assertEqual(radar.select([a, r], seen=[r.url], **kw), [a])
        self.assertEqual(radar.select([a, r], seen=[], now=NOW, days=1, limit=5), [r])
        self.assertEqual(radar.select([a, r], seen=[], now=NOW, days=14, limit=1), [a])

    def test_tracking_removed_but_meaningful_parameters_kept(self):
        self.assertEqual(radar.clean_url("https://EXAMPLE.org/post?q=9&utm_medium=rss#intro"),
                         "https://example.org/post?q=9")
        self.assertIsNone(radar.clean_url("https://user:password@example.org/post"))
        self.assertIsNone(radar.clean_url("https://example.org/hello\nworld"))
        self.assertIsNone(radar.clean_url("https://example.org:invalid/"))

    def test_malformed_and_oversized_feeds(self):
        for bad in (b"<!DOCTYPE rss><rss/>", b"<html/>", b"<rss>", b"x" * (radar.MAX_BYTES + 1)):
            with self.subTest(size=len(bad)):
                with self.assertRaises((ValueError, radar.ET.ParseError)):
                    list(radar.parse_feed(bad, SOURCE))

    def test_cli_writes_report_and_opt_in_history(self):
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d)
            (dest / "sources.json").write_text(json.dumps([SOURCE]), encoding="utf-8")
            seen, report = dest / "state" / "seen.json", dest / "out" / "radar.md"
            args = ["--sources", str(dest / "sources.json"), "--days", "14",
                    "--output", str(report), "--seen", str(seen)]
            # Mock a currently dated candidate so this test has no wall-clock dependency.
            example = ATOM.replace(b"2026-12-03T19:00:00Z",
                                   datetime.now(timezone.utc).replace(microsecond=0).isoformat().encode())
            with patch.object(radar, "fetch", return_value=example):
                self.assertEqual(radar.main(args), 0)
                self.assertFalse(seen.exists())
                self.assertEqual(radar.main(args + ["--remember"]), 0)
                self.assertIn("LLM evaluation", report.read_text())
                self.assertEqual(json.loads(seen.read_text()), ["https://example.org/eval"])
                self.assertEqual(radar.main(args), 0)
                self.assertIn("No unseen matching entries", report.read_text())

    def test_failed_feed_is_reported_separately(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = Path(d) / "sources.json", Path(d) / "report.md"
            src.write_text(json.dumps([SOURCE]), encoding="utf-8")
            with patch.object(radar, "fetch", side_effect=OSError("blocked")):
                self.assertEqual(radar.main(["--sources", str(src), "--output", str(out)]), 1)
            self.assertIn("Demo Blog: unavailable", out.read_text())


if __name__ == "__main__":
    unittest.main()
