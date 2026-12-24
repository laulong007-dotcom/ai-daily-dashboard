"""End-to-end tests at the EmailDelivery interface (no network I/O)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.channels import AI_CHANNEL, PDP_CHANNEL
from src.email_delivery import EmailDelivery, EmailMessage
from src.inspiration_synthesizer import INSPIRATIONS_FILENAME
from src.weekly_synthesizer import WEEKLY_BRIEF_FILENAME


class SpyTransport:
    def __init__(self, response: dict | None = None) -> None:
        self.sent: list[EmailMessage] = []
        self._response = response if response is not None else {"id": "msg_test_123"}

    def send(self, message: EmailMessage) -> dict:
        self.sent.append(message)
        return self._response


def _write_digest(path: Path, *, date: str, weekday: str, headline: str, category: str, color: str, title: str) -> None:
    payload = {
        "date": date,
        "weekday": weekday,
        "headline": headline,
        "categories": [
            {
                "name": category,
                "color": color,
                "items": [
                    {
                        "title": title,
                        "source": "Test Source",
                        "summary": "测试核心要点。",
                        "url": "https://example.com/article",
                    }
                ],
            }
        ],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


class EmailDeliveryTest(unittest.TestCase):
    def test_delivers_combined_multi_channel_email(self) -> None:
        transport = SpyTransport()
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _write_digest(
                data_dir / AI_CHANNEL.output_filename,
                date="2026-12-24",
                weekday="周四",
                headline="大模型推理成本继续下探",
                category="模型发布",
                color="#2563EB",
                title="新推理模型发布",
            )
            _write_digest(
                data_dir / PDP_CHANNEL.output_filename,
                date="2026-12-24",
                weekday="周四",
                headline="商品详情页首屏转化优化趋势",
                category="视觉趋势",
                color="#2563EB",
                title="Baymard PDP 主图研究",
            )

            delivery = EmailDelivery(transport=transport, data_dir=data_dir)
            result = delivery.deliver(
                channels=[AI_CHANNEL, PDP_CHANNEL],
                recipients="alice@example.com, bob@example.com",
                dashboard_url="https://example.github.io/ai-daily-dashboard/",
            )

            self.assertEqual(result.delivered_channels, ("ai", "pdp"))
            self.assertEqual(result.recipients, ("alice@example.com", "bob@example.com"))
            self.assertEqual(result.warnings, ())
            self.assertEqual(len(transport.sent), 1)

            message = transport.sent[0]
            self.assertIn("AI 日报 + 电商详情页", message.subject)
            self.assertIn("2026-12-24 周四", message.subject)
            self.assertIn("查看完整交互版看板 →", message.html)
            self.assertIn("新推理模型发布", message.html)
            self.assertIn("Baymard PDP 主图研究", message.html)
            self.assertIn("商品详情页首屏转化优化趋势", message.html)

    def test_degrades_gracefully_when_one_channel_missing(self) -> None:
        transport = SpyTransport()
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _write_digest(
                data_dir / AI_CHANNEL.output_filename,
                date="2026-12-24",
                weekday="周四",
                headline="仅 AI 频道可用",
                category="开发工具",
                color="#7C3AED",
                title="AI 编程工具更新",
            )

            delivery = EmailDelivery(transport=transport, data_dir=data_dir)
            result = delivery.deliver(
                channels=[AI_CHANNEL, PDP_CHANNEL],
                recipients="alice@example.com",
                dashboard_url="https://example.github.io/ai-daily-dashboard/",
            )

            self.assertEqual(result.delivered_channels, ("ai",))
            self.assertEqual(len(result.warnings), 1)
            self.assertIn("pdp", result.warnings[0])
            self.assertEqual(len(transport.sent), 1)
            self.assertTrue(transport.sent[0].subject.startswith("AI 日报 · 2026-12-24 周四"))
            self.assertIn("AI 编程工具更新", transport.sent[0].html)

    def test_degrades_gracefully_when_one_channel_malformed(self) -> None:
        transport = SpyTransport()
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _write_digest(
                data_dir / AI_CHANNEL.output_filename,
                date="2026-12-24",
                weekday="周四",
                headline="AI 频道正常",
                category="行业动态",
                color="#D97706",
                title="行业动态速览",
            )
            (data_dir / PDP_CHANNEL.output_filename).write_text('{"broken": true}', encoding="utf-8")

            delivery = EmailDelivery(transport=transport, data_dir=data_dir)
            result = delivery.deliver(
                channels=[AI_CHANNEL, PDP_CHANNEL],
                recipients="alice@example.com",
                dashboard_url="https://example.github.io/ai-daily-dashboard/",
            )

            self.assertEqual(result.delivered_channels, ("ai",))
            self.assertEqual(len(result.warnings), 1)
            self.assertIn("pdp", result.warnings[0])

    def test_raises_when_all_channels_unavailable(self) -> None:
        transport = SpyTransport()
        with tempfile.TemporaryDirectory() as tmpdir:
            delivery = EmailDelivery(transport=transport, data_dir=Path(tmpdir))
            with self.assertRaises(RuntimeError):
                delivery.deliver(
                    channels=[AI_CHANNEL, PDP_CHANNEL],
                    recipients="alice@example.com",
                    dashboard_url="https://example.github.io/ai-daily-dashboard/",
                )
            self.assertEqual(len(transport.sent), 0)

    def test_parses_mixed_recipient_delimiters_and_rejects_empty(self) -> None:
        transport = SpyTransport()
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _write_digest(
                data_dir / AI_CHANNEL.output_filename,
                date="2026-12-24",
                weekday="周四",
                headline="收件人解析测试",
                category="模型发布",
                color="#2563EB",
                title="测试条目",
            )
            delivery = EmailDelivery(transport=transport, data_dir=data_dir)

            result = delivery.deliver(
                channels=[AI_CHANNEL],
                recipients="a@example.com; b@example.com,  ",
                dashboard_url="https://example.github.io/ai-daily-dashboard/",
            )
            self.assertEqual(result.recipients, ("a@example.com", "b@example.com"))

            with self.assertRaises(ValueError):
                delivery.deliver(
                    channels=[AI_CHANNEL],
                    recipients=" , ; ",
                    dashboard_url="https://example.github.io/ai-daily-dashboard/",
                )

    def test_truncates_long_headline_in_subject(self) -> None:
        transport = SpyTransport()
        long_headline = "超长标题测试" * 15
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _write_digest(
                data_dir / AI_CHANNEL.output_filename,
                date="2026-12-24",
                weekday="周四",
                headline=long_headline,
                category="模型发布",
                color="#2563EB",
                title="测试条目",
            )
            delivery = EmailDelivery(transport=transport, data_dir=data_dir)
            result = delivery.deliver(
                channels=[AI_CHANNEL],
                recipients="a@example.com",
                dashboard_url="https://example.github.io/ai-daily-dashboard/",
            )
            self.assertTrue(result.subject.endswith("…"))
            headline_part = result.subject.split("｜", 1)[1]
            self.assertEqual(len(headline_part), 61)

    def test_renders_top_inspirations_block_when_present(self) -> None:
        transport = SpyTransport()
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _write_digest(
                data_dir / AI_CHANNEL.output_filename,
                date="2026-12-24",
                weekday="周四",
                headline="灵感测试头条",
                category="模型发布",
                color="#2563EB",
                title="测试条目",
            )
            inspirations_payload = {
                "date": "2026-12-24",
                "weekday": "周四",
                "intro": "今日灵感导语",
                "sparks": [
                    {
                        "lens": "cross_pollination",
                        "lensLabel": "⚡ 跨界碰撞",
                        "color": "#2563EB",
                        "title": "把 Agent 护栏搬进商品详情页",
                        "oneLiner": "用结构化约束卡片替代大段说明文字。",
                        "insight": "详细推演内容。",
                        "experiment": "15 分钟微实验。",
                        "sources": [],
                    },
                    {
                        "lens": "contrarian",
                        "lensLabel": "🤔 反常识一问",
                        "color": "#D97706",
                        "title": "减少信息密度反而提升转化？",
                        "oneLiner": "首屏只保留 1 个决策锚点。",
                        "insight": "详细推演内容。",
                        "experiment": "15 分钟微实验。",
                        "sources": [],
                    },
                ],
            }
            (data_dir / INSPIRATIONS_FILENAME).write_text(
                json.dumps(inspirations_payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            delivery = EmailDelivery(transport=transport, data_dir=data_dir)
            result = delivery.deliver(
                channels=[AI_CHANNEL],
                recipients="alice@example.com",
                dashboard_url="https://example.github.io/ai-daily-dashboard/",
            )

            self.assertEqual(result.warnings, ())
            html = transport.sent[0].html
            self.assertIn("✦ 今日灵感速览", html)
            self.assertIn("把 Agent 护栏搬进商品详情页", html)
            self.assertIn("用结构化约束卡片替代大段说明文字。", html)
            self.assertIn("https://example.github.io/ai-daily-dashboard/?channel=inspirations", html)

    def test_degrades_gracefully_when_inspirations_malformed(self) -> None:
        transport = SpyTransport()
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _write_digest(
                data_dir / AI_CHANNEL.output_filename,
                date="2026-12-24",
                weekday="周四",
                headline="灵感降级测试",
                category="模型发布",
                color="#2563EB",
                title="测试条目",
            )
            (data_dir / INSPIRATIONS_FILENAME).write_text("{not-valid-json", encoding="utf-8")

            delivery = EmailDelivery(transport=transport, data_dir=data_dir)
            result = delivery.deliver(
                channels=[AI_CHANNEL],
                recipients="alice@example.com",
                dashboard_url="https://example.github.io/ai-daily-dashboard/",
            )

            self.assertEqual(len(transport.sent), 1)
            self.assertEqual(len(result.warnings), 1)
            self.assertIn("今日灵感", result.warnings[0])
            self.assertNotIn("✦ 今日灵感速览", transport.sent[0].html)


    def test_renders_weekly_brief_only_when_date_matches_today(self) -> None:
        transport = SpyTransport()
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _write_digest(
                data_dir / AI_CHANNEL.output_filename,
                date="2026-12-27",
                weekday="周日",
                headline="周日头条动态",
                category="模型发布",
                color="#2563EB",
                title="测试条目",
            )
            weekly_payload = {
                "date": "2026-12-27",
                "weekday": "周日",
                "periodStart": "2026-12-21",
                "periodEnd": "2026-12-27",
                "headline": "本周最强跨界暗线：界面减法与本地闭环",
                "themes": [
                    {
                        "title": "交互减法胜过功能堆砌",
                        "signal": "多天信号共同指向首屏极简锚点。",
                        "implication": "先砍冗余说明再谈转化优化。",
                        "relatedDates": ["2026-12-21", "2026-12-27"],
                    }
                ],
                "weekendProject": {
                    "title": "2 小时极简首屏自检表",
                    "goal": "产出一页可复用的首屏诊断清单。",
                    "steps": ["挑 3 条灵感", "搭 HTML 自检表"],
                },
            }
            (data_dir / WEEKLY_BRIEF_FILENAME).write_text(
                json.dumps(weekly_payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            delivery = EmailDelivery(transport=transport, data_dir=data_dir)
            result = delivery.deliver(
                channels=[AI_CHANNEL],
                recipients="alice@example.com",
                dashboard_url="https://example.github.io/ai-daily-dashboard/",
            )

            self.assertEqual(result.warnings, ())
            self.assertIn("周报特刊", result.subject)
            html = transport.sent[0].html
            self.assertIn("🗓️ 本周灵感复盘", html)
            self.assertIn("交互减法胜过功能堆砌", html)
            self.assertIn("2 小时极简首屏自检表", html)

    def test_omits_weekly_brief_on_weekdays_when_brief_is_older(self) -> None:
        transport = SpyTransport()
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            _write_digest(
                data_dir / AI_CHANNEL.output_filename,
                date="2026-12-28",
                weekday="周一",
                headline="周一常规头条",
                category="模型发布",
                color="#2563EB",
                title="测试条目",
            )
            weekly_payload = {
                "date": "2026-12-27",
                "weekday": "周日",
                "periodStart": "2026-12-21",
                "periodEnd": "2026-12-27",
                "headline": "昨日周报头条",
                "themes": [
                    {
                        "title": "昨日周报暗线",
                        "signal": "信号",
                        "implication": "启示",
                        "relatedDates": ["2026-12-27"],
                    }
                ],
            }
            (data_dir / WEEKLY_BRIEF_FILENAME).write_text(
                json.dumps(weekly_payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            delivery = EmailDelivery(transport=transport, data_dir=data_dir)
            result = delivery.deliver(
                channels=[AI_CHANNEL],
                recipients="alice@example.com",
                dashboard_url="https://example.github.io/ai-daily-dashboard/",
            )

            self.assertNotIn("周报特刊", result.subject)
            self.assertNotIn("🗓️ 本周灵感复盘", transport.sent[0].html)

if __name__ == "__main__":
    unittest.main()
