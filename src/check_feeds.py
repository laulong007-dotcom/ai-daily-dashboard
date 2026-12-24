"""Standalone CLI to inspect RSS Feed health across registered Channels without calling Gemini."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Sequence

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.channels import CHANNELS, ChannelSpec  # noqa: E402
from src.digest_pipeline import (  # noqa: E402
    FeedFetcher,
    FeedHealthEntry,
    RssFeedFetcher,
    write_feed_health_report,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="独立巡检各频道 RSS 信源连通性（不消耗 Gemini 额度）。")
    parser.add_argument(
        "--channel",
        action="append",
        choices=sorted(CHANNELS.keys()),
        help="指定要巡检的 Channel ID（可多次传入）；不传则巡检全部已注册频道。",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT_DIR / "public" / "data",
        help="健康度报告输出目录，默认 public/data。",
    )
    parser.add_argument(
        "--write-report",
        action="store_true",
        help="将巡检结果写入 public/data/feed_health.json。",
    )
    return parser.parse_args(argv)


def resolve_channels(selected_ids: list[str] | None) -> list[ChannelSpec]:
    if not selected_ids:
        return list(CHANNELS.values())
    seen: set[str] = set()
    ordered: list[ChannelSpec] = []
    for channel_id in selected_ids:
        if channel_id not in seen:
            seen.add(channel_id)
            ordered.append(CHANNELS[channel_id])
    return ordered


def inspect_channels(
    channels: Sequence[ChannelSpec],
    fetcher: FeedFetcher | None = None,
) -> list[FeedHealthEntry]:
    active_fetcher = fetcher or RssFeedFetcher()
    entries: list[FeedHealthEntry] = []
    for channel in channels:
        for feed in channel.feeds:
            started = time.perf_counter()
            try:
                articles = active_fetcher.fetch(
                    feed,
                    limit=channel.limit_per_feed,
                    summary_char_limit=channel.summary_char_limit,
                )
                elapsed_ms = int((time.perf_counter() - started) * 1000)
                status = "ok" if articles else "empty"
                entries.append(
                    FeedHealthEntry(
                        channel_id=channel.id,
                        feed_name=feed.name,
                        url=feed.url,
                        status=status,
                        article_count=len(articles),
                        duration_ms=elapsed_ms,
                    )
                )
            except Exception as exc:  # noqa: BLE001
                elapsed_ms = int((time.perf_counter() - started) * 1000)
                entries.append(
                    FeedHealthEntry(
                        channel_id=channel.id,
                        feed_name=feed.name,
                        url=feed.url,
                        status="error",
                        article_count=0,
                        duration_ms=elapsed_ms,
                        error=str(exc)[:240],
                    )
                )
    return entries


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    channels = resolve_channels(args.channel)
    entries = inspect_channels(channels)

    icons = {"ok": "✅", "empty": "⚠️", "error": "❌"}
    for entry in entries:
        icon = icons.get(entry.status, "•")
        detail = f"{entry.article_count} 条 ({entry.duration_ms}ms)"
        if entry.error:
            detail += f" — {entry.error}"
        print(f"{icon} [{entry.channel_id}] {entry.feed_name}: {detail}")

    if args.write_report:
        report_path = write_feed_health_report(args.output_dir, entries)
        print(f"📄 已写入健康度报告：{report_path}")

    ok_count = sum(1 for e in entries if e.status == "ok")
    print(f"\n巡检汇总：{ok_count}/{len(entries)} 个信源可用")
    return 0 if ok_count > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
