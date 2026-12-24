"""End-to-end tests at the DigestPipeline interface (no network I/O)."""

from __future__ import annotations

import datetime
import json
import tempfile
import unittest
from pathlib import Path

from src.channels import AI_CHANNEL, PDP_CHANNEL, FeedSpec
from src.digest_pipeline import DigestPipeline, RawArticle


class FakeFeedFetcher:
    def __init__(self, responses: dict[str, list[RawArticle] | Exception]) -> None:
        self._responses = responses

    def fetch(self, feed: FeedSpec, limit: int, summary_char_limit: int) -> list[RawArticle]:
        outcome = self._responses.get(feed.name, [])
        if isinstance(outcome, Exception):
            raise outcome
        return outcome[:limit]


class FakeSummarizer:
    def __init__(self, outcomes: list[str | Exception]) -> None:
        self._outcomes = list(outcomes)
        self.calls: list[str] = []

    def summarize(self, prompt: str) -> str:
        self.calls.append(prompt)
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class DigestPipelineTest(unittest.TestCase):
    def _utc_time(self, year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime.datetime:
        return datetime.datetime(year, month, day, hour, minute, tzinfo=datetime.timezone.utc)

    def test_happy_path_normalizes_colors_and_uses_beijing_date(self) -> None:
        fetcher = FakeFeedFetcher(
            {
                "Baymard Institute": [
                    RawArticle("Baymard Institute", "PDP UX Study", "Key findings", "https://baymard.com/1")
                ],
                "Shopify Blog": [
                    RawArticle("Shopify Blog", "AIGC Studio", "Faster shoots", "https://shopify.com/1")
                ],
            }
        )
        llm_json = json.dumps(
            {
                "date": "1999-01-01",
                "weekday": "周一",
                "headline": "商品详情页进入 AI 视觉提效期",
                "categories": [
                    {
                        "name": "交互案例",
                        "color": "#000000",
                        "items": [
                            {
                                "title": "Baymard 详情页转化研究",
                                "source": "Baymard Institute",
                                "summary": "首屏信息层级直接影响加购率。",
                                "url": "https://baymard.com/1",
                            }
                        ],
                    },
                    {
                        "name": "AIGC提效",
                        "color": "#111111",
                        "items": [
                            {
                                "title": "Shopify AI 商拍流程",
                                "source": "Shopify Blog",
                                "summary": "批量生成商品场景图降低成本。",
                                "url": "https://shopify.com/1",
                            }
                        ],
                    },
                ],
            },
            ensure_ascii=False,
        )
        summarizer = FakeSummarizer([llm_json])

        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = DigestPipeline(
                feed_fetcher=fetcher,
                summarizer=summarizer,
                output_dir=Path(tmpdir),
                sleep_fn=lambda _: None,
                now_fn=lambda: self._utc_time(2026, 12, 23, 23, 30),
            )
            result = pipeline.run_channel(PDP_CHANNEL)

            self.assertEqual(result.channel_id, "pdp")
            self.assertEqual(result.article_count, 2)
            self.assertEqual(result.item_count, 2)
            self.assertEqual(result.warnings, ())

            written = json.loads((Path(tmpdir) / "pdp_latest.json").read_text(encoding="utf-8"))
            self.assertEqual(written["date"], "2026-12-24")
            self.assertEqual(written["weekday"], "周四")
            colors = {cat["name"]: cat["color"] for cat in written["categories"]}
            self.assertEqual(colors, {"交互案例": "#059669", "AIGC提效": "#7C3AED"})

    def test_single_feed_failure_skips_and_continues(self) -> None:
        fetcher = FakeFeedFetcher(
            {
                "Baymard Institute": TimeoutError("read timed out"),
                "Shopify Blog": [
                    RawArticle("Shopify Blog", "PDP Layout", "Summary", "https://shopify.com/2")
                ],
            }
        )
        llm_json = json.dumps(
            {
                "headline": "单源容错测试",
                "categories": [
                    {
                        "name": "视觉趋势",
                        "color": "#2563EB",
                        "items": [
                            {
                                "title": "PDP 视觉趋势",
                                "source": "Shopify Blog",
                                "summary": "简洁首图转化更高。",
                                "url": "https://shopify.com/2",
                            }
                        ],
                    }
                ],
            },
            ensure_ascii=False,
        )
        summarizer = FakeSummarizer([llm_json])

        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = DigestPipeline(
                feed_fetcher=fetcher,
                summarizer=summarizer,
                output_dir=Path(tmpdir),
                sleep_fn=lambda _: None,
            )
            result = pipeline.run_channel(PDP_CHANNEL)

            self.assertEqual(result.article_count, 1)
            self.assertEqual(result.item_count, 1)
            self.assertTrue(any("Baymard Institute" in w for w in result.warnings))

    def test_empty_articles_trips_circuit_breaker_and_preserves_old_digest(self) -> None:
        fetcher = FakeFeedFetcher(
            {
                "Baymard Institute": TimeoutError("network down"),
                "Shopify Blog": [],
            }
        )
        summarizer = FakeSummarizer(["{}"])

        with tempfile.TemporaryDirectory() as tmpdir:
            existing = Path(tmpdir) / "pdp_latest.json"
            existing.write_text('{"headline": "keep-me"}', encoding="utf-8")

            pipeline = DigestPipeline(
                feed_fetcher=fetcher,
                summarizer=summarizer,
                output_dir=Path(tmpdir),
                sleep_fn=lambda _: None,
            )
            with self.assertRaises(RuntimeError):
                pipeline.run_channel(PDP_CHANNEL)

            self.assertEqual(len(summarizer.calls), 0)
            self.assertEqual(existing.read_text(encoding="utf-8"), '{"headline": "keep-me"}')

    def test_transient_503_retries_and_succeeds(self) -> None:
        fetcher = FakeFeedFetcher(
            {
                "Shopify Blog": [
                    RawArticle("Shopify Blog", "Item", "Summary", "https://shopify.com/3")
                ]
            }
        )
        valid_json = json.dumps(
            {
                "headline": "重试后成功",
                "categories": [
                    {
                        "name": "视觉趋势",
                        "items": [
                            {
                                "title": "测试条目",
                                "source": "Shopify Blog",
                                "summary": "要点",
                                "url": "https://shopify.com/3",
                            }
                        ],
                    }
                ],
            },
            ensure_ascii=False,
        )
        summarizer = FakeSummarizer(
            [
                RuntimeError("503 Service Unavailable"),
                RuntimeError("429 rate limit exceeded"),
                valid_json,
            ]
        )
        sleeps: list[float] = []

        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = DigestPipeline(
                feed_fetcher=fetcher,
                summarizer=summarizer,
                output_dir=Path(tmpdir),
                retry_attempts=3,
                retry_wait_seconds=5.0,
                sleep_fn=sleeps.append,
            )
            result = pipeline.run_channel(PDP_CHANNEL)

            self.assertEqual(result.item_count, 1)
            self.assertEqual(len(summarizer.calls), 3)
            self.assertEqual(sleeps, [5.0, 10.0])

    def test_non_transient_error_fails_immediately_without_retry(self) -> None:
        fetcher = FakeFeedFetcher(
            {
                "Shopify Blog": [
                    RawArticle("Shopify Blog", "Item", "Summary", "https://shopify.com/4")
                ]
            }
        )
        summarizer = FakeSummarizer([ValueError("400 invalid api key")])
        sleeps: list[float] = []

        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = DigestPipeline(
                feed_fetcher=fetcher,
                summarizer=summarizer,
                output_dir=Path(tmpdir),
                sleep_fn=sleeps.append,
            )
            with self.assertRaises(ValueError):
                pipeline.run_channel(PDP_CHANNEL)

            self.assertEqual(len(summarizer.calls), 1)
            self.assertEqual(sleeps, [])

    def test_unknown_category_merges_to_fallback_and_drops_empty_categories(self) -> None:
        fetcher = FakeFeedFetcher(
            {
                "OpenAI Blog": [
                    RawArticle("OpenAI Blog", "Release", "Details", "https://openai.com/1")
                ]
            }
        )
        llm_json = json.dumps(
            {
                "headline": "分类清洗测试",
                "categories": [
                    {"name": "研究安全", "color": "#DC2626", "items": []},
                    {
                        "name": "行业趋势",
                        "color": "#999999",
                        "items": [
                            {
                                "title": "行业趋势观察",
                                "source": "OpenAI Blog",
                                "summary": "归并至兜底分类。",
                                "url": "https://openai.com/1",
                            }
                        ],
                    },
                ],
            },
            ensure_ascii=False,
        )
        summarizer = FakeSummarizer([llm_json])

        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = DigestPipeline(
                feed_fetcher=fetcher,
                summarizer=summarizer,
                output_dir=Path(tmpdir),
                sleep_fn=lambda _: None,
            )
            result = pipeline.run_channel(AI_CHANNEL)
            written = json.loads((Path(tmpdir) / "latest.json").read_text(encoding="utf-8"))

            self.assertEqual(len(written["categories"]), 1)
            self.assertEqual(written["categories"][0]["name"], "行业动态")
            self.assertEqual(written["categories"][0]["color"], "#D97706")
            self.assertTrue(any("未知分类 [行业趋势]" in w for w in result.warnings))

    def test_malformed_llm_output_preserves_existing_digest(self) -> None:
        fetcher = FakeFeedFetcher(
            {
                "Shopify Blog": [
                    RawArticle("Shopify Blog", "Item", "Summary", "https://shopify.com/5")
                ]
            }
        )
        summarizer = FakeSummarizer([json.dumps({"headline": "无内容", "categories": []})])

        with tempfile.TemporaryDirectory() as tmpdir:
            existing = Path(tmpdir) / "pdp_latest.json"
            existing.write_text('{"headline": "previous-good"}', encoding="utf-8")

            pipeline = DigestPipeline(
                feed_fetcher=fetcher,
                summarizer=summarizer,
                output_dir=Path(tmpdir),
                sleep_fn=lambda _: None,
            )
            with self.assertRaises(ValueError):
                pipeline.run_channel(PDP_CHANNEL)

            self.assertEqual(existing.read_text(encoding="utf-8"), '{"headline": "previous-good"}')

    def test_run_channels_isolates_failure_per_channel(self) -> None:
        fetcher = FakeFeedFetcher(
            {
                "OpenAI Blog": [
                    RawArticle("OpenAI Blog", "News", "Summary", "https://openai.com/2")
                ],
                "Baymard Institute": TimeoutError("down"),
                "Shopify Blog": TimeoutError("down"),
            }
        )
        ai_json = json.dumps(
            {
                "headline": "AI 频道正常",
                "categories": [
                    {
                        "name": "模型发布",
                        "items": [
                            {
                                "title": "新模型发布",
                                "source": "OpenAI Blog",
                                "summary": "性能提升。",
                                "url": "https://openai.com/2",
                            }
                        ],
                    }
                ],
            },
            ensure_ascii=False,
        )
        summarizer = FakeSummarizer([ai_json])

        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = DigestPipeline(
                feed_fetcher=fetcher,
                summarizer=summarizer,
                output_dir=Path(tmpdir),
                sleep_fn=lambda _: None,
            )
            results, errors = pipeline.run_channels([AI_CHANNEL, PDP_CHANNEL])

            self.assertEqual([r.channel_id for r in results], ["ai"])
            self.assertEqual(list(errors.keys()), ["pdp"])
            self.assertTrue((Path(tmpdir) / "latest.json").exists())
            self.assertFalse((Path(tmpdir) / "pdp_latest.json").exists())


if __name__ == "__main__":
    unittest.main()
