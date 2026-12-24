"""Tests for FocusProfile loading and injection into InspirationSynthesizer and WeeklySynthesizer."""

from __future__ import annotations

import datetime
import json
import tempfile
import unittest
from pathlib import Path

from src.channels import AI_CHANNEL
from src.digest_pipeline import BEIJING_TZ
from src.focus_profile import FOCUS_FILENAME, load_focus_profile
from src.inspiration_synthesizer import INSPIRATIONS_HISTORY_FILENAME, InspirationSynthesizer
from src.weekly_synthesizer import WeeklySynthesizer


class CaptureSummarizer:
    def __init__(self, payload: dict) -> None:
        self._payload = payload
        self.prompts: list[str] = []

    def summarize(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return json.dumps(self._payload, ensure_ascii=False)


class FocusProfileTest(unittest.TestCase):
    def test_load_focus_profile_handles_missing_valid_and_corrupt(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            empty = load_focus_profile(data_dir)
            self.assertTrue(empty.is_empty)
            self.assertEqual(empty.to_prompt_block(), "")

            (data_dir / FOCUS_FILENAME).write_text(
                json.dumps(
                    {
                        "projects": ["  电商详情页 3.0 视觉改版 ", "电商详情页 3.0 视觉改版", ""],
                        "blockers": ["AI 商拍光影质感不够自然"],
                        "updatedAt": "2026-12-24",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            loaded = load_focus_profile(data_dir)
            self.assertFalse(loaded.is_empty)
            self.assertEqual(loaded.projects, ("电商详情页 3.0 视觉改版",))
            self.assertEqual(loaded.blockers, ("AI 商拍光影质感不够自然",))
            self.assertIn("电商详情页 3.0 视觉改版", loaded.to_prompt_block("daily"))
            self.assertIn("AI 商拍光影质感不够自然", loaded.to_prompt_block("weekly"))

            warnings: list[str] = []
            (data_dir / FOCUS_FILENAME).write_text("{corrupt", encoding="utf-8")
            broken = load_focus_profile(data_dir, warnings)
            self.assertTrue(broken.is_empty)
            self.assertEqual(len(warnings), 1)

    def test_inspiration_synthesizer_injects_focus_profile_into_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            (data_dir / AI_CHANNEL.output_filename).write_text(
                json.dumps(
                    {
                        "date": "2026-12-24",
                        "weekday": "周四",
                        "headline": "AI 新动态",
                        "categories": [
                            {
                                "name": "模型发布",
                                "color": "#2563EB",
                                "items": [
                                    {
                                        "title": "视觉生成模型升级",
                                        "source": "OpenAI Blog",
                                        "summary": "可控光影能力提升。",
                                        "url": "https://openai.com/1",
                                    }
                                ],
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (data_dir / FOCUS_FILENAME).write_text(
                json.dumps(
                    {
                        "projects": ["商拍工作流提效"],
                        "blockers": ["材质反光失真"],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            summarizer = CaptureSummarizer(
                {
                    "intro": "聚焦商拍与可控光影",
                    "sparks": [
                        {
                            "lens": "ready_to_use",
                            "title": "可控光影商拍实验",
                            "one_liner": "直接解决材质反光失真",
                            "insight": "利用新模型光影锚点约束产品材质。",
                            "experiment": "拿 1 张金属水壶白底图做 3 组打光测试。",
                            "sources": [
                                {
                                    "title": "视觉生成模型升级",
                                    "channel": "AI 日报",
                                    "url": "https://openai.com/1",
                                }
                            ],
                        }
                    ],
                }
            )
            synth = InspirationSynthesizer(
                summarizer=summarizer,
                data_dir=data_dir,
                sleep_fn=lambda _: None,
            )
            synth.synthesize([AI_CHANNEL])
            self.assertEqual(len(summarizer.prompts), 1)
            self.assertIn("商拍工作流提效", summarizer.prompts[0])
            self.assertIn("材质反光失真", summarizer.prompts[0])

    def test_weekly_synthesizer_injects_focus_profile_into_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            (data_dir / INSPIRATIONS_HISTORY_FILENAME).write_text(
                json.dumps(
                    {
                        "entries": [
                            {
                                "date": "2026-12-26",
                                "weekday": "周六",
                                "intro": "信号 A",
                                "sparks": [{"lensLabel": "⚡ 跨界碰撞", "title": "灵感 A", "insight": "洞察 A"}],
                            },
                            {
                                "date": "2026-12-27",
                                "weekday": "周日",
                                "intro": "信号 B",
                                "sparks": [{"lensLabel": "🛠 拿来即用", "title": "灵感 B", "insight": "洞察 B"}],
                            },
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (data_dir / FOCUS_FILENAME).write_text(
                json.dumps(
                    {
                        "projects": ["交互动效规范库"],
                        "blockers": ["微交互验收标准不统一"],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            summarizer = CaptureSummarizer(
                {
                    "headline": "本周复盘",
                    "themes": [
                        {
                            "title": "动效规范工程化",
                            "signal": "多天出现设计系统信号",
                            "implication": "用 Token 统一微交互参数",
                            "relatedDates": ["2026-12-26", "2026-12-27"],
                        }
                    ],
                    "weekendProject": {
                        "title": "搭建 5 个核心微交互验收样板",
                        "goal": "产出可直接对比的 HTML 动效基准页",
                        "steps": ["挑 5 个高频组件", "定义缓动曲线"],
                        "starterPrompt": "请帮我写一个单页微交互验收基准...",
                    },
                }
            )
            sunday = datetime.datetime(2026, 12, 27, 9, 0, tzinfo=BEIJING_TZ)
            res = WeeklySynthesizer(
                summarizer=summarizer,
                data_dir=data_dir,
                sleep_fn=lambda _: None,
                now_fn=lambda: sunday,
            ).synthesize()
            self.assertTrue(res.generated)
            self.assertIn("交互动效规范库", summarizer.prompts[0])
            self.assertIn("微交互验收标准不统一", summarizer.prompts[0])


if __name__ == "__main__":
    unittest.main()
