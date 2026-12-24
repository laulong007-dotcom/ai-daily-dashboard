"""Channel specifications for AI Daily Dashboard."""

from dataclasses import dataclass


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

    @property
    def color_by_category(self) -> dict[str, str]:
        return {category.name: category.color for category in self.categories}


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
)

CHANNELS: dict[str, ChannelSpec] = {
    AI_CHANNEL.id: AI_CHANNEL,
    PDP_CHANNEL.id: PDP_CHANNEL,
}
