"""Tests for FeedHealthReport recording in DigestPipeline and standalone check_feeds CLI."""

from __future__ import annotations

import datetime
import json
import tempfile
import unittest
from pathlib import Path

from src.channels import DESIGN_CHANNEL, PDP_CHANNEL, FeedSpec
from src.check_feeds import inspect_channels
from src.digest_pipeline import (
    BEIJING_TZ,
    FEED_HEALTH_FILENAME,
    DigestPipeline,
    RawArticle,
)


class FakeFeedFetcher:
    def __init__(self, responses: dict[str, list[RawArticle] | Exception]) -> None:
        self._responses = responses

    def fetch(self, feed: FeedSpec, limit: int, summary_char_limit: int) -> list[RawArticle]:
        outcome = self._responses.get(feed.name, [])
        if isinstance(outcome, Exception):
            raise outcome
        return outcome[:limit]


class FakeSummarizer:
    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def summarize(self, prompt: str) -> str:
        return json.dumps(self._payload, ensure_ascii=False)


class FeedHealthTest(unittest.TestCase):
    def test_run_channels_writes_feed_health_report_including_errors_and_empty(self) -> None:
        fetcher = FakeFeedFetcher(
            {
                "Baymard Institute": TimeoutError("connection timed out"),
                "Shopify Blog": [
                    RawArticle("Shopify Blog", "PDP Layout", "Summary", "https://shopify.com/1")
                ],
                "Codrops": [],
                "Awwwards": RuntimeError("HTTP 503"),
                "It's Nice That": [],
                "Smashing Magazine": [],
                "CSS-Tricks": [],
            }
        )
        summarizer = FakeSummarizer(
            {
                "headline": "健康度测试",
                "categories": [
                    {
                        "name": "视觉趋势",
                        "items": [
                            {
                                "title": "测试条目",
                                "source": "Shopify Blog",
                                "summary": "要点",
                                "url": "https://shopify.com/1",
                            }
                        ],
                    }
                ],
            }
        )
        fixed_now = datetime.datetime(2026, 12, 24, 10, 0, tzinfo=BEIJING_TZ)

        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            pipeline = DigestPipeline(
                feed_fetcher=fetcher,
                summarizer=summarizer,
                output_dir=out_dir,
                sleep_fn=lambda _: None,
                now_fn=lambda: fixed_now,
            )
            results, errors = pipeline.run_channels([PDP_CHANNEL, DESIGN_CHANNEL])

            self.assertEqual(len(results), 1)
            self.assertEqual(results[0].channel_id, "pdp")
            self.assertIn("design", errors)

            health_path = out_dir / FEED_HEALTH_FILENAME
            self.assertTrue(health_path.exists())
            report = json.loads(health_path.read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["total"], 7)
            self.assertEqual(report["summary"]["ok"], 1)
            self.assertEqual(report["summary"]["error"], 2)
            self.assertEqual(report["summary"]["empty"], 4)

            by_name = {f["feedName"]: f for f in report["feeds"]}
            self.assertEqual(by_name["Shopify Blog"]["status"], "ok")
            self.assertEqual(by_name["Shopify Blog"]["articleCount"], 1)
            self.assertEqual(by_name["Baymard Institute"]["status"], "error")
            self.assertIn("timed out", by_name["Baymard Institute"]["error"])
            self.assertEqual(by_name["Codrops"]["status"], "empty")

    def test_inspect_channels_collects_health_without_llm(self) -> None:
        fetcher = FakeFeedFetcher(
            {
                "Codrops": [
                    RawArticle("Codrops", "WebGL Demo", "Motion study", "https://tympanus.net/1")
                ],
                "Awwwards": TimeoutError("timeout"),
            }
        )
        entries = inspect_channels([DESIGN_CHANNEL], fetcher=fetcher)
        self.assertEqual(len(entries), len(DESIGN_CHANNEL.feeds))
        by_name = {e.feed_name: e for e in entries}
        self.assertEqual(by_name["Codrops"].status, "ok")
        self.assertEqual(by_name["Awwwards"].status, "error")
        self.assertEqual(by_name["CSS-Tricks"].status, "empty")


if __name__ == "__main__":
    unittest.main()
