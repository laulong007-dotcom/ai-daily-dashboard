"""Thin CLI entry point for delivering daily HTML email Digests via EmailDelivery.

环境变量：
    RESEND_API_KEY  必填，Resend 控制台生成的 API Key。
    TO_EMAIL        必填，收件人地址；多个收件人用英文逗号或分号分隔。
    DASHBOARD_URL   必填，GitHub Pages 看板地址，渲染成邮件顶部按钮链接。
    FROM_EMAIL      可选，发件人；默认使用 Resend 测试发件人。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# Support both `python src/render_email.py` and `python -m src.render_email`.
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.channels import CHANNELS, ChannelSpec  # noqa: E402
from src.email_delivery import (  # noqa: E402
    DEFAULT_DATA_DIR,
    DEFAULT_FROM,
    EmailDelivery,
    ResendTransport,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="渲染并发送每日情报合刊邮件。")
    parser.add_argument(
        "--channel",
        action="append",
        choices=sorted(CHANNELS.keys()),
        help="指定要包含的 Channel ID（可多次传入）；不传则发送所有默认进入邮件的频道。",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help="Digest JSON 所在目录，默认 public/data。",
    )
    return parser.parse_args(argv)


def resolve_channels(selected_ids: list[str] | None) -> list[ChannelSpec]:
    if not selected_ids:
        return [channel for channel in CHANNELS.values() if channel.include_in_email]
    seen: set[str] = set()
    ordered: list[ChannelSpec] = []
    for channel_id in selected_ids:
        if channel_id not in seen:
            seen.add(channel_id)
            ordered.append(CHANNELS[channel_id])
    return ordered


def _require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"缺少必需的环境变量：{name}")
    return value


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    api_key = _require_env("RESEND_API_KEY")
    to_email = _require_env("TO_EMAIL")
    dashboard_url = _require_env("DASHBOARD_URL")
    sender = os.environ.get("FROM_EMAIL", "").strip() or DEFAULT_FROM

    channels = resolve_channels(args.channel)
    delivery = EmailDelivery(
        transport=ResendTransport(api_key=api_key),
        data_dir=args.data_dir,
    )
    result = delivery.deliver(
        channels=channels,
        recipients=to_email,
        dashboard_url=dashboard_url,
        sender=sender,
    )

    print(f"✅ 邮件已发送：{', '.join(result.recipients)}")
    print(f"   频道：{', '.join(result.delivered_channels)}")
    print(f"   标题：{result.subject}")
    print(f"   Resend 返回：{json.dumps(result.transport_response, ensure_ascii=False)}")
    for warning in result.warnings:
        print(f"   ⚠️ {warning}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - Actions 日志需要清晰的中文报错
        print(f"❌ 发送邮件失败：{exc}", file=sys.stderr)
        sys.exit(1)
