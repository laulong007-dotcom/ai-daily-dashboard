"""Channel specifications and ChannelManifest export for AI Daily Dashboard."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

MANIFEST_FILENAME = "channels.json"


@dataclass(frozen=True)
class FeedSpec:
    name: str
    url: str


@dataclass(frozen=True)
class CategorySpec:
    name: str
    color: str


@dataclass(frozen=True)
class ChannelSpec:
    id: str
    display_name: str
    feeds: tuple[FeedSpec, ...]
    categories: tuple[CategorySpec, ...]
    fallback_category: str
    output_filename: str
    limit_per_feed: int
    summary_char_limit: int
    editor_role: str
    item_count_range: str
    title_max_chars: int
    summary_max_chars: int
    selection_guidance: str
    headline_guidance: str
    dashboard_title: str
    dashboard_subtitle: str
    headline_label: str
    sources_meta: str
    include_in_email: bool = True

    @property
    def color_by_category(self) -> dict[str, str]:
        return {category.name: category.color for category in self.categories}

    def to_manifest_entry(self) -> dict[str, object]:
        return {
            "id": self.id,
            "displayName": self.display_name,
            "dataUrl": f"./data/{self.output_filename}",
            "title": self.dashboard_title,
            "sub": self.dashboard_subtitle,
            "headlineLabel": self.headline_label,
            "sourcesMeta": self.sources_meta,
            "categoryCount": len(self.categories),
            "donutSub": f"本期 {len(self.categories)} 大维度",
            "includeInEmail": self.include_in_email,
        }


AI_CHANNEL = ChannelSpec(
    id="ai",
    display_name="AI 日报",
    feeds=(
        FeedSpec("OpenAI Blog", "https://openai.com/news/rss.xml"),
        FeedSpec("Hugging Face", "https://huggingface.co/blog/feed.xml"),
        FeedSpec("GitHub Blog", "https://github.blog/feed/"),
        FeedSpec("Google AI", "https://blog.google/technology/ai/rss/"),
        FeedSpec("TechCrunch AI", "https://techcrunch.com/category/artificial-intelligence/feed/"),
        FeedSpec("Latent Space", "https://www.latent.space/feed"),
        FeedSpec("Matt Wolfe (YT)", "https://www.youtube.com/feeds/videos.xml?channel_id=UChpleBmo18P08aKCIgti38g"),
        FeedSpec("AI Explained (YT)", "https://www.youtube.com/feeds/videos.xml?channel_id=UCNJ1Ymd5yFuUPtn21xtRbbw"),
        FeedSpec("Pixaroma (YT)", "https://www.youtube.com/feeds/videos.xml?channel_id=UCmMbwA-s3GZDKVzGZ-kPwaQ"),
    ),
    categories=(
        CategorySpec("模型发布", "#2563EB"),
        CategorySpec("产品应用", "#059669"),
        CategorySpec("开发工具", "#7C3AED"),
        CategorySpec("研究安全", "#DC2626"),
        CategorySpec("行业动态", "#D97706"),
    ),
    fallback_category="行业动态",
    output_filename="latest.json",
    limit_per_feed=5,
    summary_char_limit=300,
    editor_role="专业的 AI 早报主编",
    item_count_range="10-15",
    title_max_chars=20,
    summary_max_chars=60,
    selection_guidance="挑选最有价值的资讯，翻译并精炼为适合卡片式早报阅读的中文 JSON。",
    headline_guidance="一句话概括今日核心趋势",
    dashboard_title="Dashboard Overview",
    dashboard_subtitle="每日自动抓取并由 Gemini 精炼的 AI 行业动态与开发情报",
    headline_label="✦ 今日核心趋势",
    sources_meta="官方博客、社区汇总与 YouTube",
    include_in_email=True,
)

PDP_CHANNEL = ChannelSpec(
    id="pdp",
    display_name="电商详情页",
    feeds=(
        FeedSpec("Baymard Institute", "https://baymard.com/blog/feed.xml"),
        FeedSpec("Shopify Blog", "https://www.shopify.com/blog.atom"),
    ),
    categories=(
        CategorySpec("平台规则", "#DC2626"),
        CategorySpec("视觉趋势", "#2563EB"),
        CategorySpec("交互案例", "#059669"),
        CategorySpec("AIGC提效", "#7C3AED"),
    ),
    fallback_category="视觉趋势",
    output_filename="pdp_latest.json",
    limit_per_feed=8,
    summary_char_limit=350,
    editor_role="资深的电商视觉与商品详情页（PDP）情报主编",
    item_count_range="8-12",
    title_max_chars=22,
    summary_max_chars=65,
    selection_guidance=(
        "挑选最有价值的资讯（优先保留与商品详情页、主图转化、电商 UX 交互、视觉趋势、AIGC 商拍提效相关的内容），"
        "翻译并精炼为适合卡片式看板阅读的中文 JSON。"
    ),
    headline_guidance="一句话概括本期电商详情页与转化体验核心趋势",
    dashboard_title="电商详情页情报看板",
    dashboard_subtitle="聚焦商品详情页 UX 研究、视觉趋势、转化体验与 AIGC 商拍提效",
    headline_label="✦ 电商详情页核心趋势",
    sources_meta="Baymard Institute 与 Shopify 等",
    include_in_email=True,
)

DESIGN_CHANNEL = ChannelSpec(
    id="design",
    display_name="视觉与动效",
    feeds=(
        FeedSpec("Codrops", "https://tympanus.net/codrops/feed/"),
        FeedSpec("Awwwards", "https://www.awwwards.com/blog/feed/"),
        FeedSpec("It's Nice That", "https://www.itsnicethat.com/rss"),
        FeedSpec("Smashing Magazine", "https://www.smashingmagazine.com/feed/"),
        FeedSpec("CSS-Tricks", "https://css-tricks.com/feed/"),
    ),
    categories=(
        CategorySpec("交互动效", "#7C3AED"),
        CategorySpec("视觉美学", "#EC4899"),
        CategorySpec("设计系统", "#2563EB"),
        CategorySpec("创意前沿", "#059669"),
    ),
    fallback_category="视觉美学",
    output_filename="design_latest.json",
    limit_per_feed=6,
    summary_char_limit=350,
    editor_role="深耕数字视觉美学、交互动效与创意前端的跨界设计主编",
    item_count_range="8-12",
    title_max_chars=22,
    summary_max_chars=65,
    selection_guidance=(
        "挑选最具视觉启发性与交互工艺价值的资讯（优先保留微交互动效、WebGL/CSS 创意实验、"
        "版式与色彩美学、品牌视觉趋势、设计系统演化），翻译并精炼为适合卡片式看板阅读的中文 JSON。"
    ),
    headline_guidance="一句话概括本期视觉美学与交互动效核心趋势",
    dashboard_title="视觉美学与交互动效",
    dashboard_subtitle="精选国际前沿视觉设计、微交互动效、WebGL 创意实验与设计系统动态",
    headline_label="✦ 视觉与动效核心趋势",
    sources_meta="Codrops、Awwwards、It's Nice That 等",
    include_in_email=False,
)

CHANNELS: dict[str, ChannelSpec] = {
    AI_CHANNEL.id: AI_CHANNEL,
    PDP_CHANNEL.id: PDP_CHANNEL,
    DESIGN_CHANNEL.id: DESIGN_CHANNEL,
}


def build_channel_manifest(channels: Sequence[ChannelSpec] | None = None) -> dict[str, object]:
    """Build the ChannelManifest payload consumed by the web dashboard."""
    active = list(CHANNELS.values()) if channels is None else list(channels)
    if not active:
        raise ValueError("ChannelManifest 至少需要包含一个 Channel。")
    return {
        "defaultChannel": active[0].id,
        "channels": [channel.to_manifest_entry() for channel in active],
    }


def write_channel_manifest(
    output_dir: Path,
    channels: Sequence[ChannelSpec] | None = None,
) -> Path:
    """Atomically write ChannelManifest (`channels.json`) to `output_dir`."""
    manifest = build_channel_manifest(channels)
    out_path = Path(output_dir) / MANIFEST_FILENAME
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(out_path)
    return out_path
