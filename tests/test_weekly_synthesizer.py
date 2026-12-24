"""End-to-end tests for WeeklySynthesizer (Sunday WeeklyBrief synthesis, zero network I/O)."""

from __future__ import annotations

import datetime
import json
import tempfile
import unittest
from pathlib import Path

from src.digest_pipeline import BEIJING_TZ
from src.inspiration_synthesizer import INSPIRATIONS_HISTORY_FILENAME
from src.weekly_synthesizer import WEEKLY_BRIEF_FILENAME, WeeklySynthesizer


class StubSummarizer:
    def __init__(self, responses: list[str | Exception]) -> None:
        self._responses = list(responses)
        self.prompts: list[str] = []

    def summarize(self, prompt: str) -> str:
        self.prompts.append(prompt)
        nxt = self._responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


def _write_history(data_dir: Path, dates: list[str]) -> None:
    entries = [
        {
            "date": date,
            "weekday": "周日",
            "intro": f"{date} 导语",
            "sparks": [
                {
                    "lens": "cross_pollination",
                    "lensLabel": "⚡ 跨界碰撞",
                    "color": "#2563EB",
                    "title": f"跨界信号 {date}",
                    "oneLiner": f"{date} 一句话启发",
                    "insight": f"{date} 底层逻辑推演",
                    "experiment": "15 分钟微实验",
                    "sources": [],
                }
            ],
        }
        for date in dates
    ]
    payload = {
        "updatedAt": dates[0] if dates else "",
        "maxDays": 14,
        "entries": entries,
    }
    (data_dir / INSPIRATIONS_HISTORY_FILENAME).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _valid_weekly_response() -> str:
    return json.dumps(
        {
            "headline": "从工具自动化走向界面减法与可验证工作流",
            "themes": [
                {
                    "title": "交互减法胜过功能堆砌",
                    "signal": "本周三天多次出现首屏聚焦与单锚点交互案例。",
                    "implication": "产品改版优先砍掉冗余说明，把信任证明前置。",
                    "relatedDates": ["2026-12-21", "2026-12-24", "2026-12-27"],
                },
                {
                    "title": "本地轻量工作流崛起",
                    "signal": "多篇开源更新强调零依赖与浏览器本地持久化。",
                    "implication": "小工具不必急着上后端，先用 JSON + localStorage 跑通闭环。",
                    "relatedDates": ["2026-12-22", "2026-12-26"],
                },
                {
                    "title": "跨频道信号共振价值放大",
                    "signal": "AI 工程护栏与电商详情页转化逻辑在结构化表达上高度一致。",
                    "implication": "把工程校验清单改造成面向消费者的对比卡片。",
                    "relatedDates": ["2026-12-23", "2026-12-27"],
                },
            ],
            "weekendProject": {
                "title": "用 2 小时做一个极简首屏诊断清单",
                "goal": "产出一页可直接复用的高转化首屏自检表和 3 个改造样例。",
                "steps": [
                    "挑出本周收藏的 3 张灵感卡并提炼共同痛点",
                    "用单页 HTML 搭一个 5 项打分自检卡片",
                    "拿自己正在做的一个真实页面跑一遍并记录前后对比",
                ],
                "starterPrompt": "请扮演资深产品与增长顾问，结合我本周收集的 3 条跨界暗线，帮我把一个商品详情页首屏拆解成 5 个可量化的减法改造动作。",
            },
        },
        ensure_ascii=False,
    )


class WeeklySynthesizerTest(unittest.TestCase):
    def test_skips_on_non_sunday_without_calling_summarizer(self) -> None:
        # 2026-12-24 is Thursday (weekday == 3)
        thursday = datetime.datetime(2026, 12, 24, 9, 0, tzinfo=BEIJING_TZ)
        summarizer = StubSummarizer([_valid_weekly_response()])

        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _write_history(data_dir, ["2026-12-24", "2026-12-23", "2026-12-22"])
            synth = WeeklySynthesizer(
                summarizer=summarizer,
                data_dir=data_dir,
                now_fn=lambda: thursday,
            )
            result = synth.synthesize(force=False)

            self.assertFalse(result.generated)
            self.assertIsNone(result.output_path)
            self.assertIn("非周日", result.skipped_reason or "")
            self.assertEqual(len(summarizer.prompts), 0)
            self.assertFalse((data_dir / WEEKLY_BRIEF_FILENAME).exists())

    def test_synthesizes_weekly_brief_on_sunday_with_7_day_window(self) -> None:
        # 2026-12-27 is Sunday (weekday == 6)
        sunday = datetime.datetime(2026, 12, 27, 9, 0, tzinfo=BEIJING_TZ)
        summarizer = StubSummarizer([_valid_weekly_response()])

        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            # 9 days in archive -> should cap to latest 7 days (2026-12-21..2026-12-27)
            dates = [f"2026-12-{day:02d}" for day in range(27, 18, -1)]
            _write_history(data_dir, dates)

            synth = WeeklySynthesizer(
                summarizer=summarizer,
                data_dir=data_dir,
                now_fn=lambda: sunday,
            )
            result = synth.synthesize()

            self.assertTrue(result.generated)
            self.assertEqual(result.source_days, 7)
            self.assertEqual(result.theme_count, 3)
            self.assertEqual(result.output_path, data_dir / WEEKLY_BRIEF_FILENAME)

            saved = json.loads((data_dir / WEEKLY_BRIEF_FILENAME).read_text(encoding="utf-8"))
            self.assertEqual(saved["date"], "2026-12-27")
            self.assertEqual(saved["weekday"], "周日")
            self.assertEqual(saved["periodStart"], "2026-12-21")
            self.assertEqual(saved["periodEnd"], "2026-12-27")
            self.assertEqual(len(saved["themes"]), 3)
            self.assertEqual(saved["weekendProject"]["title"], "用 2 小时做一个极简首屏诊断清单")
            self.assertEqual(len(saved["weekendProject"]["steps"]), 3)
            self.assertIn("2026-12-21", summarizer.prompts[0])
            self.assertNotIn("2026-12-19", summarizer.prompts[0])

    def test_force_allows_weekday_generation(self) -> None:
        thursday = datetime.datetime(2026, 12, 24, 9, 0, tzinfo=BEIJING_TZ)
        summarizer = StubSummarizer([_valid_weekly_response()])

        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _write_history(data_dir, ["2026-12-24", "2026-12-23"])
            synth = WeeklySynthesizer(
                summarizer=summarizer,
                data_dir=data_dir,
                now_fn=lambda: thursday,
            )
            result = synth.synthesize(force=True)
            self.assertTrue(result.generated)
            self.assertEqual(result.source_days, 2)
            self.assertTrue((data_dir / WEEKLY_BRIEF_FILENAME).exists())

    def test_skips_when_archive_has_fewer_than_min_days_or_corrupt(self) -> None:
        sunday = datetime.datetime(2026, 12, 27, 9, 0, tzinfo=BEIJING_TZ)
        summarizer = StubSummarizer([_valid_weekly_response()])

        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _write_history(data_dir, ["2026-12-27"])
            synth = WeeklySynthesizer(
                summarizer=summarizer,
                data_dir=data_dir,
                now_fn=lambda: sunday,
            )
            result = synth.synthesize()
            self.assertFalse(result.generated)
            self.assertIn("不足 2 天", result.skipped_reason or "")
            self.assertEqual(len(summarizer.prompts), 0)

            (data_dir / INSPIRATIONS_HISTORY_FILENAME).write_text("{corrupt", encoding="utf-8")
            corrupt_result = synth.synthesize()
            self.assertFalse(corrupt_result.generated)
            self.assertEqual(len(corrupt_result.warnings), 1)
            self.assertEqual(len(summarizer.prompts), 0)

    def test_refuses_to_overwrite_existing_brief_on_empty_themes(self) -> None:
        sunday = datetime.datetime(2026, 12, 27, 9, 0, tzinfo=BEIJING_TZ)
        summarizer = StubSummarizer([json.dumps({"headline": "空周报", "themes": []})])

        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _write_history(data_dir, ["2026-12-27", "2026-12-26"])
            existing = data_dir / WEEKLY_BRIEF_FILENAME
            existing.write_text('{"date": "2026-12-20", "preserved": true}', encoding="utf-8")

            synth = WeeklySynthesizer(
                summarizer=summarizer,
                data_dir=data_dir,
                now_fn=lambda: sunday,
            )
            with self.assertRaises(ValueError):
                synth.synthesize()

            self.assertIn("preserved", existing.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
