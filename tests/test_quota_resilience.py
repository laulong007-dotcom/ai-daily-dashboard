"""Tests for 7-day SeenUrlStore dedup, unchanged-channel skip, and GeminiSummarizer resilience."""

from __future__ import annotations

import datetime
import json
import tempfile
import unittest
from pathlib import Path

from src.channels import PDP_CHANNEL, FeedSpec
from src.digest_pipeline import (
    BEIJING_TZ,
    FEED_HEALTH_FILENAME,
    SEEN_URLS_FILENAME,
    DigestPipeline,
    GeminiSummarizer,
    RawArticle,
    parse_fallback_models,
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
        self.calls: list[str] = []

    def summarize(self, prompt: str) -> str:
        self.calls.append(prompt)
        return json.dumps(self._payload, ensure_ascii=False)


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class QuotaResilienceTest(unittest.TestCase):
    def _sample_pdp_payload(self, title: str = "PDP 新研究") -> dict:
        return {
            "headline": "PDP 趋势更新",
            "categories": [
                {
                    "name": "视觉趋势",
                    "items": [
                        {
                            "title": title,
                            "source": "Shopify Blog",
                            "summary": "要点摘要",
                            "url": "https://shopify.com/1",
                        }
                    ],
                }
            ],
        }

    def test_unchanged_channel_skips_llm_preserves_digest_and_marks_health(self) -> None:
        fetcher = FakeFeedFetcher(
            {
                "Shopify Blog": [
                    RawArticle("Shopify Blog", "Same Post", "Summary", "https://shopify.com/1")
                ]
            }
        )
        summarizer = FakeSummarizer(self._sample_pdp_payload())
        day1 = datetime.datetime(2026, 12, 24, 9, 0, tzinfo=BEIJING_TZ)
        day2 = datetime.datetime(2026, 12, 25, 9, 0, tzinfo=BEIJING_TZ)

        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            p1 = DigestPipeline(
                feed_fetcher=fetcher,
                summarizer=summarizer,
                output_dir=out_dir,
                sleep_fn=lambda _: None,
                now_fn=lambda: day1,
            )
            results1, errors1 = p1.run_channels([PDP_CHANNEL])
            self.assertEqual(len(results1), 1)
            self.assertFalse(results1[0].skipped_unchanged)
            self.assertEqual(errors1, {})
            self.assertEqual(len(summarizer.calls), 1)

            # Second day with identical feed URL: should skip LLM and mark unchanged
            p2 = DigestPipeline(
                feed_fetcher=fetcher,
                summarizer=summarizer,
                output_dir=out_dir,
                sleep_fn=lambda _: None,
                now_fn=lambda: day2,
            )
            results2, errors2 = p2.run_channels([PDP_CHANNEL])
            self.assertEqual(len(results2), 1)
            self.assertTrue(results2[0].skipped_unchanged)
            self.assertEqual(errors2, {})
            self.assertEqual(len(summarizer.calls), 1)  # still 1 call total!

            health = json.loads((out_dir / FEED_HEALTH_FILENAME).read_text(encoding="utf-8"))
            self.assertEqual(health["channels"]["pdp"], "unchanged")

            # Existing digest from day1 is preserved
            digest = json.loads((out_dir / "pdp_latest.json").read_text(encoding="utf-8"))
            self.assertEqual(digest["date"], "2026-12-24")

    def test_seen_urls_expire_after_retention_window_and_ignore_seen_overrides(self) -> None:
        fetcher = FakeFeedFetcher(
            {
                "Shopify Blog": [
                    RawArticle("Shopify Blog", "Old Post", "Summary", "https://shopify.com/1")
                ]
            }
        )
        summarizer = FakeSummarizer(self._sample_pdp_payload())
        day1 = datetime.datetime(2026, 12, 10, 9, 0, tzinfo=BEIJING_TZ)
        day2 = datetime.datetime(2026, 12, 11, 9, 0, tzinfo=BEIJING_TZ)
        day10 = datetime.datetime(2026, 12, 20, 9, 0, tzinfo=BEIJING_TZ)

        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            DigestPipeline(
                feed_fetcher=fetcher,
                summarizer=summarizer,
                output_dir=out_dir,
                sleep_fn=lambda _: None,
                now_fn=lambda: day1,
            ).run_channel(PDP_CHANNEL)
            self.assertEqual(len(summarizer.calls), 1)

            # ignore_seen=True forces LLM call even next day
            res_forced = DigestPipeline(
                feed_fetcher=fetcher,
                summarizer=summarizer,
                output_dir=out_dir,
                sleep_fn=lambda _: None,
                now_fn=lambda: day2,
                ignore_seen=True,
            ).run_channel(PDP_CHANNEL)
            self.assertFalse(res_forced.skipped_unchanged)
            self.assertEqual(len(summarizer.calls), 2)

            # After > 7 days retention window, URL expires and is processed again
            res_expired = DigestPipeline(
                feed_fetcher=fetcher,
                summarizer=summarizer,
                output_dir=out_dir,
                sleep_fn=lambda _: None,
                now_fn=lambda: day10,
            ).run_channel(PDP_CHANNEL)
            self.assertFalse(res_expired.skipped_unchanged)
            self.assertEqual(len(summarizer.calls), 3)

    def test_malformed_seen_urls_file_degrades_gracefully(self) -> None:
        fetcher = FakeFeedFetcher(
            {
                "Shopify Blog": [
                    RawArticle("Shopify Blog", "Fresh", "Summary", "https://shopify.com/9")
                ]
            }
        )
        summarizer = FakeSummarizer(self._sample_pdp_payload())

        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            (out_dir / SEEN_URLS_FILENAME).write_text("{broken json", encoding="utf-8")
            result = DigestPipeline(
                feed_fetcher=fetcher,
                summarizer=summarizer,
                output_dir=out_dir,
                sleep_fn=lambda _: None,
            ).run_channel(PDP_CHANNEL)
            self.assertFalse(result.skipped_unchanged)
            self.assertEqual(result.item_count, 1)
            self.assertTrue(any(SEEN_URLS_FILENAME in w for w in result.warnings))

    def test_gemini_summarizer_enforces_pacing_between_calls(self) -> None:
        clock = FakeClock(start=100.0)
        sleeps: list[float] = []

        def fake_sleep(seconds: float) -> None:
            sleeps.append(seconds)
            clock.advance(seconds)

        summarizer = GeminiSummarizer(
            api_key="test-key",
            model="gemini-3.5-flash-lite",
            min_interval_seconds=5.0,
            sleep_fn=fake_sleep,
            clock_fn=clock,
            invoke_fn=lambda model, prompt: f'{{"model":"{model}"}}',
        )

        summarizer.summarize("first")
        clock.advance(1.5)
        summarizer.summarize("second")

        self.assertEqual(len(sleeps), 1)
        self.assertAlmostEqual(sleeps[0], 3.5, places=2)

    def test_gemini_summarizer_exponential_backoff_and_fallback_model(self) -> None:
        clock = FakeClock(start=0.0)
        sleeps: list[float] = []
        called_models: list[str] = []

        def fake_sleep(seconds: float) -> None:
            sleeps.append(seconds)
            clock.advance(seconds)

        def fake_invoke(model: str, prompt: str) -> str:
            called_models.append(model)
            if model == "gemini-3.5-flash-lite":
                raise RuntimeError("429 RESOURCE_EXHAUSTED")
            return '{"ok": true}'

        summarizer = GeminiSummarizer(
            api_key="test-key",
            model="gemini-3.5-flash-lite",
            fallback_models=("gemini-2.5-flash-lite",),
            min_interval_seconds=0.0,
            retry_attempts=2,
            retry_wait_seconds=10.0,
            jitter_max_seconds=2.0,
            sleep_fn=fake_sleep,
            clock_fn=clock,
            rand_fn=lambda: 0.5,  # deterministic +1.0s jitter
            invoke_fn=fake_invoke,
        )

        out = summarizer.summarize("prompt")
        self.assertEqual(out, '{"ok": true}')
        self.assertEqual(summarizer.last_model_used, "gemini-2.5-flash-lite")
        self.assertEqual(
            called_models,
            [
                "gemini-3.5-flash-lite",
                "gemini-3.5-flash-lite",
                "gemini-3.5-flash-lite",
                "gemini-2.5-flash-lite",
            ],
        )
        # Backoff: 10*2^0 + 1.0 = 11.0, 10*2^1 + 1.0 = 21.0
        self.assertEqual(sleeps, [11.0, 21.0])

    def test_gemini_summarizer_non_transient_error_fails_without_fallback(self) -> None:
        called_models: list[str] = []

        def fake_invoke(model: str, prompt: str) -> str:
            called_models.append(model)
            raise ValueError("400 invalid api key")

        summarizer = GeminiSummarizer(
            api_key="bad-key",
            model="gemini-3.5-flash-lite",
            fallback_models=("gemini-2.5-flash-lite",),
            min_interval_seconds=0.0,
            sleep_fn=lambda _: None,
            invoke_fn=fake_invoke,
        )
        with self.assertRaises(ValueError):
            summarizer.summarize("prompt")
        self.assertEqual(called_models, ["gemini-3.5-flash-lite"])

    def test_parse_fallback_models(self) -> None:
        self.assertEqual(parse_fallback_models(None), ())
        self.assertEqual(
            parse_fallback_models(" gemini-2.5-flash-lite, gemini-2.5-flash ; gemini-2.5-flash-lite "),
            ("gemini-2.5-flash-lite", "gemini-2.5-flash"),
        )


if __name__ == "__main__":
    unittest.main()
