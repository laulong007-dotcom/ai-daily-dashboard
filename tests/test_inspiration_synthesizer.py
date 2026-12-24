"""End-to-end tests at the InspirationSynthesizer interface (no network I/O)."""

from __future__ import annotations

import datetime
import json
import tempfile
import unittest
from pathlib import Path

from src.channels import AI_CHANNEL, PDP_CHANNEL
from src.inspiration_synthesizer import (
    INSPIRATIONS_FILENAME,
    INSPIRATIONS_HISTORY_FILENAME,
    InspirationSynthesizer,
)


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


def _valid_llm_response(title: str = "测试灵感标题", intro: str = "测试导语") -> str:
    return json.dumps(
        {
            "intro": intro,
            "sparks": [
                {
                    "lens": "wild_spark",
                    "title": title,
                    "one_liner": "一句话启发",
                    "insight": "底层迁移逻辑。",
                    "experiment": "15 分钟试玩。",
                    "sources": [],
                }
            ],
        },
        ensure_ascii=False,
    )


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
            self.assertEqual(result.archived_days, 1)
            self.assertTrue(any("未知透镜" in w for w in result.warnings))

            written = json.loads((data_dir / INSPIRATIONS_FILENAME).read_text(encoding="utf-8"))
            self.assertEqual(written["date"], "2026-12-24")
            self.assertEqual(written["weekday"], "周四")
            self.assertEqual(written["sparks"][0]["lensLabel"], "⚡ 跨界碰撞")
            self.assertEqual(written["sparks"][0]["color"], "#2563EB")
            self.assertEqual(written["sparks"][1]["lens"], "ready_to_use")

            archive = json.loads((data_dir / INSPIRATIONS_HISTORY_FILENAME).read_text(encoding="utf-8"))
            self.assertEqual(archive["updatedAt"], "2026-12-24")
            self.assertEqual(len(archive["entries"]), 1)
            self.assertEqual(archive["entries"][0]["date"], "2026-12-24")

    def test_retries_on_transient_503_and_succeeds(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _seed_digest(data_dir / AI_CHANNEL.output_filename, "AI", "新模型", "https://example.com/1")
            summarizer = FakeSummarizer([RuntimeError("503 overloaded"), _valid_llm_response("自由发散测试", "重试成功")])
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

    def test_updates_archive_idempotently_and_caps_rolling_window(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _seed_digest(data_dir / AI_CHANNEL.output_filename, "AI", "新模型", "https://example.com/1")
            seed_archive = {
                "updatedAt": "2026-12-23",
                "maxDays": 3,
                "entries": [
                    {"date": "2026-12-24", "weekday": "周四", "intro": "旧版今天", "sparks": [{"title": "旧今天"}]},
                    {"date": "2026-12-23", "weekday": "周三", "intro": "昨天", "sparks": [{"title": "昨天灵感"}]},
                    {"date": "2026-12-22", "weekday": "周二", "intro": "前天", "sparks": [{"title": "前天灵感"}]},
                    {"date": "2026-12-21", "weekday": "周一", "intro": "大前天", "sparks": [{"title": "将被裁剪"}]},
                ],
            }
            (data_dir / INSPIRATIONS_HISTORY_FILENAME).write_text(
                json.dumps(seed_archive, ensure_ascii=False), encoding="utf-8"
            )

            summarizer = FakeSummarizer([_valid_llm_response("新版今天灵感", "新版今天")])
            synthesizer = InspirationSynthesizer(
                summarizer=summarizer,
                data_dir=data_dir,
                sleep_fn=lambda _: None,
                now_fn=lambda: self._utc_time(2026, 12, 24, 1, 0),
                archive_days=3,
            )

            result = synthesizer.synthesize([AI_CHANNEL])
            self.assertEqual(result.archived_days, 3)

            archive = json.loads((data_dir / INSPIRATIONS_HISTORY_FILENAME).read_text(encoding="utf-8"))
            dates = [e["date"] for e in archive["entries"]]
            self.assertEqual(dates, ["2026-12-24", "2026-12-23", "2026-12-22"])
            self.assertEqual(archive["entries"][0]["intro"], "新版今天")

    def test_injects_recent_sparks_for_anti_repetition_excluding_today(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _seed_digest(data_dir / AI_CHANNEL.output_filename, "AI", "新模型", "https://example.com/1")
            seed_archive = {
                "updatedAt": "2026-12-24",
                "maxDays": 14,
                "entries": [
                    {"date": "2026-12-24", "sparks": [{"lensLabel": "⚡ 跨界碰撞", "title": "今日重跑应排除"}]},
                    {"date": "2026-12-23", "sparks": [{"lensLabel": "🛠 拿来即用", "title": "昨日去重标题"}]},
                    {"date": "2026-12-22", "sparks": [{"lensLabel": "🤔 反常识一问", "title": "前日去重标题"}]},
                    {"date": "2026-12-21", "sparks": [{"lensLabel": "🌌 自由发散", "title": "超窗外旧标题"}]},
                ],
            }
            (data_dir / INSPIRATIONS_HISTORY_FILENAME).write_text(
                json.dumps(seed_archive, ensure_ascii=False), encoding="utf-8"
            )

            summarizer = FakeSummarizer([_valid_llm_response("全新角度")])
            synthesizer = InspirationSynthesizer(
                summarizer=summarizer,
                data_dir=data_dir,
                sleep_fn=lambda _: None,
                now_fn=lambda: self._utc_time(2026, 12, 24, 1, 0),
                dedup_lookback_days=2,
            )

            synthesizer.synthesize([AI_CHANNEL])
            prompt = summarizer.calls[0]
            self.assertIn("昨日去重标题", prompt)
            self.assertIn("前日去重标题", prompt)
            self.assertNotIn("今日重跑应排除", prompt)
            self.assertNotIn("超窗外旧标题", prompt)

    def test_malformed_archive_does_not_block_synthesis(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _seed_digest(data_dir / AI_CHANNEL.output_filename, "AI", "新模型", "https://example.com/1")
            (data_dir / INSPIRATIONS_HISTORY_FILENAME).write_text("{corrupt-json", encoding="utf-8")

            summarizer = FakeSummarizer([_valid_llm_response("灾备恢复灵感")])
            synthesizer = InspirationSynthesizer(
                summarizer=summarizer,
                data_dir=data_dir,
                sleep_fn=lambda _: None,
                now_fn=lambda: self._utc_time(2026, 12, 24, 1, 0),
            )

            result = synthesizer.synthesize([AI_CHANNEL])
            self.assertEqual(result.spark_count, 1)
            self.assertEqual(result.archived_days, 1)
            self.assertTrue(any("历史归档" in w for w in result.warnings))

            rebuilt = json.loads((data_dir / INSPIRATIONS_HISTORY_FILENAME).read_text(encoding="utf-8"))
            self.assertEqual(len(rebuilt["entries"]), 1)
            self.assertEqual(rebuilt["entries"][0]["sparks"][0]["title"], "灾备恢复灵感")


if __name__ == "__main__":
    unittest.main()
