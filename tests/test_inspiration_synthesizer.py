"""End-to-end tests at the InspirationSynthesizer interface (no network I/O)."""

from __future__ import annotations

import datetime
import json
import tempfile
import unittest
from pathlib import Path

from src.channels import AI_CHANNEL, PDP_CHANNEL
from src.inspiration_synthesizer import INSPIRATIONS_FILENAME, InspirationSynthesizer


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


def _seed_digest(path: Path, headline: str, title: str, url: str) -> None:
    payload = {
        "date": "2026-12-24",
        "weekday": "周四",
        "headline": headline,
        "categories": [
            {
                "name": "测试分类",
                "color": "#2563EB",
                "items": [
                    {
                        "title": title,
                        "source": "Test Source",
                        "summary": "测试摘要",
                        "url": url,
                    }
                ],
            }
        ],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


class InspirationSynthesizerTest(unittest.TestCase):
    def _utc_time(self, year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime.datetime:
        return datetime.datetime(year, month, day, hour, minute, tzinfo=datetime.timezone.utc)

    def test_synthesizes_cross_channel_sparks_with_canonical_lenses_and_utc8_date(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _seed_digest(data_dir / AI_CHANNEL.output_filename, "AI 趋势", "AI 动画工具", "https://example.com/ai")
            _seed_digest(data_dir / PDP_CHANNEL.output_filename, "PDP 趋势", "视觉降退货", "https://example.com/pdp")

            llm_response = json.dumps(
                {
                    "date": "2000-01-01",
                    "intro": "今天的跨界火花",
                    "sparks": [
                        {
                            "lens": "cross_pollination",
                            "title": "动效尺码卡",
                            "one_liner": "用 3 秒轻动效降退货。",
                            "insight": "动态展示面料垂感比静态图更直观。",
                            "experiment": "画一张 3 秒循环分镜。",
                            "sources": [
                                {"title": "AI 动画工具", "channel": "AI 日报", "url": "https://example.com/ai"}
                            ],
                        },
                        {
                            "lens": "unknown_lens_name",
                            "title": "发散脑洞",
                            "one_liner": "不限类目的创意。",
                            "insight": "把机制迁移到日常生活。",
                            "experiment": "花 15 分钟写个原型。",
                            "sources": [],
                        },
                    ],
                },
                ensure_ascii=False,
            )
            summarizer = FakeSummarizer([llm_response])
            synthesizer = InspirationSynthesizer(
                summarizer=summarizer,
                data_dir=data_dir,
                sleep_fn=lambda _: None,
                now_fn=lambda: self._utc_time(2026, 12, 23, 23, 45),
            )

            result = synthesizer.synthesize([AI_CHANNEL, PDP_CHANNEL])
            self.assertEqual(result.source_channels, ("ai", "pdp"))
            self.assertEqual(result.spark_count, 2)
            self.assertTrue(any("未知透镜" in w for w in result.warnings))

            written = json.loads((data_dir / INSPIRATIONS_FILENAME).read_text(encoding="utf-8"))
            self.assertEqual(written["date"], "2026-12-24")
            self.assertEqual(written["weekday"], "周四")
            self.assertEqual(written["sparks"][0]["lensLabel"], "⚡ 跨界碰撞")
            self.assertEqual(written["sparks"][0]["color"], "#2563EB")
            self.assertEqual(written["sparks"][1]["lens"], "ready_to_use")

    def test_retries_on_transient_503_and_succeeds(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _seed_digest(data_dir / AI_CHANNEL.output_filename, "AI", "新模型", "https://example.com/1")
            valid = json.dumps(
                {
                    "intro": "重试成功",
                    "sparks": [
                        {
                            "lens": "wild_spark",
                            "title": "自由发散测试",
                            "one_liner": "一句话启发",
                            "insight": "底层迁移逻辑。",
                            "experiment": "15 分钟试玩。",
                            "sources": [],
                        }
                    ],
                },
                ensure_ascii=False,
            )
            summarizer = FakeSummarizer([RuntimeError("503 overloaded"), valid])
            sleeps: list[float] = []

            synthesizer = InspirationSynthesizer(
                summarizer=summarizer,
                data_dir=data_dir,
                retry_wait_seconds=3.0,
                sleep_fn=sleeps.append,
            )
            result = synthesizer.synthesize([AI_CHANNEL])
            self.assertEqual(result.spark_count, 1)
            self.assertEqual(sleeps, [3.0])

    def test_missing_digests_trips_circuit_breaker_and_preserves_old_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            existing = data_dir / INSPIRATIONS_FILENAME
            existing.write_text('{"intro": "keep-old"}', encoding="utf-8")

            summarizer = FakeSummarizer(["{}"])
            synthesizer = InspirationSynthesizer(
                summarizer=summarizer,
                data_dir=data_dir,
                sleep_fn=lambda _: None,
            )
            with self.assertRaises(RuntimeError):
                synthesizer.synthesize([AI_CHANNEL, PDP_CHANNEL])

            self.assertEqual(len(summarizer.calls), 0)
            self.assertEqual(existing.read_text(encoding="utf-8"), '{"intro": "keep-old"}')

    def test_empty_sparks_preserves_old_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _seed_digest(data_dir / AI_CHANNEL.output_filename, "AI", "新模型", "https://example.com/1")
            existing = data_dir / INSPIRATIONS_FILENAME
            existing.write_text('{"intro": "keep-old"}', encoding="utf-8")

            summarizer = FakeSummarizer([json.dumps({"intro": "空", "sparks": []})])
            synthesizer = InspirationSynthesizer(
                summarizer=summarizer,
                data_dir=data_dir,
                sleep_fn=lambda _: None,
            )
            with self.assertRaises(ValueError):
                synthesizer.synthesize([AI_CHANNEL])

            self.assertEqual(existing.read_text(encoding="utf-8"), '{"intro": "keep-old"}')


if __name__ == "__main__":
    unittest.main()
