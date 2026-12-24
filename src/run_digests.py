"""CLI entry point for generating Digests, ChannelManifest, InspirationBrief, and Sunday WeeklyBrief."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# Support both `python -m src.run_digests` and `python src/run_digests.py`.
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.channels import CHANNELS, ChannelSpec, write_channel_manifest  # noqa: E402
from src.digest_pipeline import (  # noqa: E402
    DEFAULT_MODEL,
    DigestPipeline,
    GeminiSummarizer,
    RssFeedFetcher,
    parse_fallback_models,
)
from src.inspiration_synthesizer import (  # noqa: E402
    INSPIRATIONS_FILENAME,
    InspirationSynthesizer,
)
from src.weekly_synthesizer import WeeklySynthesizer  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="抓取并生成每日情报 Digest、今日灵感与周日复盘。")
    parser.add_argument(
        "--channel",
        action="append",
        choices=sorted(CHANNELS.keys()),
        help="指定要运行的 Channel ID（可多次传入）；不传则运行全部已注册频道。",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT_DIR / "public" / "data",
        help="Digest JSON 输出目录，默认 public/data。",
    )
    parser.add_argument(
        "--ignore-seen",
        action="store_true",
        help="忽略近 7 天已读去重索引，强制重新总结所有抓取到的文章。",
    )
    parser.add_argument(
        "--skip-inspirations",
        action="store_true",
        help="跳过今日灵感（inspirations.json）合成。",
    )
    parser.add_argument(
        "--skip-weekly",
        action="store_true",
        help="跳过周日周报复盘（weekly_brief.json）合成。",
    )
    parser.add_argument(
        "--force-weekly",
        action="store_true",
        help="忽略周日判断，强制生成一期本周灵感复盘（weekly_brief.json）。",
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


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("❌ 缺少必需的环境变量：GEMINI_API_KEY", file=sys.stderr)
        return 1

    manifest_path = write_channel_manifest(args.output_dir)
    print(f"✅ 已同步频道清单：{manifest_path}")

    primary_model = os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL
    fallback_models = parse_fallback_models(os.environ.get("GEMINI_FALLBACK_MODELS"))
    summarizer = GeminiSummarizer(
        api_key=api_key,
        model=primary_model,
        fallback_models=fallback_models,
    )
    channels = resolve_channels(args.channel)
    pipeline = DigestPipeline(
        feed_fetcher=RssFeedFetcher(),
        summarizer=summarizer,
        output_dir=args.output_dir,
        ignore_seen=args.ignore_seen,
    )

    results, errors = pipeline.run_channels(channels)

    updated_count = 0
    for result in results:
        if result.skipped_unchanged:
            print(
                f"⏭️ [{result.channel_id}] 今日无新增文章（已过滤 {result.article_count} 条已读），"
                f"跳过 Gemini 调用并保留 {result.output_path}"
            )
        else:
            updated_count += 1
            print(
                f"✅ [{result.channel_id}] 已生成 {result.output_path} "
                f"（新文章 {result.article_count} 条 → 精选 {result.item_count} 条）"
            )
        for warning in result.warnings:
            print(f"   ⚠️ {warning}")

    for channel_id, exc in errors.items():
        print(f"❌ [{channel_id}] 生成失败（已保留旧版 JSON）：{exc}", file=sys.stderr)

    if not results:
        print("❌ 所有频道均生成失败，中止本次构建。", file=sys.stderr)
        return 1

    if not args.skip_inspirations:
        insp_path = Path(args.output_dir) / INSPIRATIONS_FILENAME
        if updated_count == 0 and insp_path.exists():
            print("⏭️ [inspirations] 所有频道今日均无新文章，跳过灵感重算并保留旧版 inspirations.json")
        else:
            try:
                synthesizer = InspirationSynthesizer(
                    summarizer=summarizer,
                    data_dir=args.output_dir,
                )
                insp = synthesizer.synthesize(list(CHANNELS.values()))
                print(
                    f"✨ [inspirations] 已生成 {insp.output_path} "
                    f"（融合 {', '.join(insp.source_channels)} → {insp.spark_count} 张灵感卡）"
                )
                for warning in insp.warnings:
                    print(f"   ⚠️ {warning}")
            except Exception as exc:  # noqa: BLE001 - never fail main digest build
                print(f"⚠️ [inspirations] 合成失败（已降级跳过，不影响主频道）：{exc}", file=sys.stderr)

    if not args.skip_weekly:
        try:
            weekly = WeeklySynthesizer(
                summarizer=summarizer,
                data_dir=args.output_dir,
            ).synthesize(force=args.force_weekly)
            if weekly.generated and weekly.output_path is not None:
                print(
                    f"🗓️ [weekly] 已生成 {weekly.output_path} "
                    f"（汇总近 {weekly.source_days} 天 → {weekly.theme_count} 条跨界暗线）"
                )
            elif weekly.skipped_reason:
                print(f"ℹ️ [weekly] {weekly.skipped_reason}")
            for warning in weekly.warnings:
                print(f"   ⚠️ {warning}")
        except Exception as exc:  # noqa: BLE001 - never fail main digest build
            print(f"⚠️ [weekly] 周报复盘合成失败（已降级跳过，不影响主频道）：{exc}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
