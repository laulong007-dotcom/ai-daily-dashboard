"""Deep module for fetching, summarizing, normalizing, and writing Channel Digests."""

from __future__ import annotations

import datetime
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol, Sequence

from src.channels import ChannelSpec, FeedSpec

BEIJING_TZ = datetime.timezone(datetime.timedelta(hours=8))
WEEKDAYS_ZH = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")

DEFAULT_MODEL = "gemini-3.5-flash-lite"
DEFAULT_RETRY_ATTEMPTS = 3
DEFAULT_RETRY_WAIT_SECONDS = 10.0
TRANSIENT_STATUS_CODES = frozenset({408, 429, 500, 502, 503, 504})
TRANSIENT_ERROR_KEYWORDS = (
    "503",
    "unavailable",
    "overloaded",
    "rate limit",
    "429",
    "timeout",
    "timed out",
    "deadline exceeded",
    "connection reset",
    "temporarily unavailable",
    "internal server error",
    "500",
    "502",
    "504",
)


@dataclass(frozen=True)
class RawArticle:
    source: str
    title: str
    summary: str
    url: str

    def to_dict(self) -> dict[str, str]:
        return {
            "source": self.source,
            "title": self.title,
            "summary": self.summary,
            "url": self.url,
        }


@dataclass(frozen=True)
class DigestResult:
    channel_id: str
    output_path: Path
    article_count: int
    item_count: int
    warnings: tuple[str, ...] = field(default_factory=tuple)


class FeedFetcher(Protocol):
    def fetch(self, feed: FeedSpec, limit: int, summary_char_limit: int) -> list[RawArticle]:
        """Fetch up to `limit` RawArticles from a single Feed."""


class Summarizer(Protocol):
    def summarize(self, prompt: str) -> str:
        """Return a JSON string summarizing RawArticles for a Channel."""


class RssFeedFetcher:
    """Production FeedFetcher adapter backed by feedparser."""

    def fetch(self, feed: FeedSpec, limit: int, summary_char_limit: int) -> list[RawArticle]:
        import feedparser

        parsed = feedparser.parse(feed.url)
        entries = getattr(parsed, "entries", []) or []
        if not entries and getattr(parsed, "bozo", False):
            bozo_exc = getattr(parsed, "bozo_exception", None)
            if bozo_exc is not None:
                raise RuntimeError(f"RSS 解析失败: {bozo_exc}")

        return [
            RawArticle(
                source=feed.name,
                title=str(entry.get("title", "")).strip(),
                summary=str(entry.get("summary", "")).strip()[:summary_char_limit],
                url=str(entry.get("link", "")).strip(),
            )
            for entry in entries[:limit]
        ]


class GeminiSummarizer:
    """Production Summarizer adapter backed by google-genai."""

    def __init__(self, api_key: str, model: str = DEFAULT_MODEL, temperature: float = 0.2) -> None:
        self._api_key = api_key
        self._model = model
        self._temperature = temperature

    def summarize(self, prompt: str) -> str:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self._api_key)
        response = client.models.generate_content(
            model=self._model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=self._temperature,
            ),
        )
        return response.text


def default_beijing_now() -> datetime.datetime:
    return datetime.datetime.now(BEIJING_TZ)


def _is_transient_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None)
    if code is None:
        code = getattr(exc, "status_code", None)
    try:
        code = int(code)
    except (TypeError, ValueError):
        code = None
    if code in TRANSIENT_STATUS_CODES:
        return True

    message = str(exc).lower()
    return any(keyword in message for keyword in TRANSIENT_ERROR_KEYWORDS)


class DigestPipeline:
    """Deep module turning Channel specs into validated Digests on disk."""

    def __init__(
        self,
        feed_fetcher: FeedFetcher,
        summarizer: Summarizer,
        output_dir: Path = Path("public/data"),
        retry_attempts: int = DEFAULT_RETRY_ATTEMPTS,
        retry_wait_seconds: float = DEFAULT_RETRY_WAIT_SECONDS,
        sleep_fn: Callable[[float], None] = time.sleep,
        now_fn: Callable[[], datetime.datetime] = default_beijing_now,
    ) -> None:
        self._feed_fetcher = feed_fetcher
        self._summarizer = summarizer
        self._output_dir = Path(output_dir)
        self._retry_attempts = retry_attempts
        self._retry_wait_seconds = retry_wait_seconds
        self._sleep_fn = sleep_fn
        self._now_fn = now_fn

    def run_channel(self, channel: ChannelSpec) -> DigestResult:
        warnings: list[str] = []
        articles = self._collect_articles(channel, warnings)
        if not articles:
            raise RuntimeError(
                f"频道 [{channel.id}] 未抓取到任何 RawArticle，已熔断并保留旧版 Digest。"
            )

        now = self._now_fn().astimezone(BEIJING_TZ)
        today = now.date()
        weekday = WEEKDAYS_ZH[today.weekday()]

        prompt = self._build_prompt(channel, articles, today, weekday)
        raw_payload = self._summarize_with_retry(channel.id, prompt)
        digest = self._normalize_digest(channel, raw_payload, today, weekday, warnings)

        out_path = self._output_dir / channel.output_filename
        self._write_json_atomically(out_path, digest)

        item_count = sum(len(cat["items"]) for cat in digest["categories"])
        return DigestResult(
            channel_id=channel.id,
            output_path=out_path,
            article_count=len(articles),
            item_count=item_count,
            warnings=tuple(warnings),
        )

    def run_channels(
        self, channels: Sequence[ChannelSpec]
    ) -> tuple[list[DigestResult], dict[str, Exception]]:
        results: list[DigestResult] = []
        errors: dict[str, Exception] = {}
        for channel in channels:
            try:
                results.append(self.run_channel(channel))
            except Exception as exc:  # noqa: BLE001 - isolate failure per Channel
                errors[channel.id] = exc
        return results, errors

    def _collect_articles(self, channel: ChannelSpec, warnings: list[str]) -> list[RawArticle]:
        articles: list[RawArticle] = []
        for feed in channel.feeds:
            try:
                fetched = self._feed_fetcher.fetch(
                    feed,
                    limit=channel.limit_per_feed,
                    summary_char_limit=channel.summary_char_limit,
                )
            except Exception as exc:  # noqa: BLE001 - skip failed Feed and continue
                warnings.append(f"Feed [{feed.name}] 抓取失败，已跳过：{exc}")
                continue

            if not fetched:
                warnings.append(f"Feed [{feed.name}] 返回 0 条资讯，已跳过。")
                continue

            articles.extend(fetched)
        return articles

    def _build_prompt(
        self,
        channel: ChannelSpec,
        articles: Sequence[RawArticle],
        today: datetime.date,
        weekday: str,
    ) -> str:
        category_list = "、".join(cat.name for cat in channel.categories)
        category_colors = "\n".join(
            f"- {cat.name}: {cat.color}" for cat in channel.categories
        )
        example_cat = channel.categories[0]
        raw_json = json.dumps([article.to_dict() for article in articles], ensure_ascii=False)

        return (
            f"你是一位{channel.editor_role}。请从以下抓取的原始资讯中挑选最有价值的 {channel.item_count_range} 条，\n"
            f"{channel.selection_guidance}\n\n"
            f"要求：\n"
            f"1. 严格归入以下 {len(channel.categories)} 个分类之一：{category_list}。\n"
            f"   各分类标准色值：\n{category_colors}\n"
            f"2. 每条 title 简明扼要（{channel.title_max_chars}字以内），"
            f"summary 为 1-2 句核心要点（{channel.summary_max_chars}字以内）。\n"
            f"3. 保留原始 source 和 url。\n"
            f"4. 仅输出合法 JSON，结构如下：\n"
            f"{{\n"
            f'  "date": "{today.isoformat()}",\n'
            f'  "weekday": "{weekday}",\n'
            f'  "headline": "{channel.headline_guidance}",\n'
            f'  "categories": [\n'
            f"    {{\n"
            f'      "name": "{example_cat.name}",\n'
            f'      "color": "{example_cat.color}",\n'
            f'      "items": [\n'
            f'        {{"title": "...", "source": "...", "summary": "...", "url": "..."}}\n'
            f"      ]\n"
            f"    }}\n"
            f"  ]\n"
            f"}}\n\n"
            f"原始资讯列表：\n{raw_json}\n"
        )

    def _summarize_with_retry(self, channel_id: str, prompt: str) -> dict:
        for attempt in range(1, self._retry_attempts + 2):
            try:
                raw_text = self._summarizer.summarize(prompt)
                parsed = json.loads(raw_text)
                if not isinstance(parsed, dict):
                    raise ValueError("LLM 返回的顶层 JSON 必须是对象。")
                return parsed
            except Exception as exc:
                if attempt > self._retry_attempts or not _is_transient_error(exc):
                    raise
                print(f"⚠️ [{channel_id}] 第 {attempt} 次调用 Summarizer 失败：{exc}")
                print(
                    f"   {self._retry_wait_seconds} 秒后重试，最多重试 {self._retry_attempts} 次"
                )
                self._sleep_fn(self._retry_wait_seconds)
        raise RuntimeError(f"频道 [{channel_id}] 摘要重试耗尽。")

    def _normalize_digest(
        self,
        channel: ChannelSpec,
        raw_payload: dict,
        today: datetime.date,
        weekday: str,
        warnings: list[str],
    ) -> dict:
        headline = raw_payload.get("headline")
        if not isinstance(headline, str) or not headline.strip():
            raise ValueError(f"频道 [{channel.id}] Digest 缺少有效的 headline 字段。")

        raw_categories = raw_payload.get("categories")
        if not isinstance(raw_categories, list):
            raise ValueError(f"频道 [{channel.id}] Digest 的 categories 必须是数组。")

        color_map = channel.color_by_category
        if channel.fallback_category not in color_map:
            raise ValueError(
                f"频道 [{channel.id}] 配置错误：fallback_category={channel.fallback_category} 不在分类列表中。"
            )

        grouped_items: dict[str, list[dict[str, str]]] = {cat.name: [] for cat in channel.categories}

        for index, raw_cat in enumerate(raw_categories):
            if not isinstance(raw_cat, dict):
                warnings.append(f"categories[{index}] 不是对象，已忽略。")
                continue

            raw_name = str(raw_cat.get("name", "")).strip()
            raw_items = raw_cat.get("items")
            if not isinstance(raw_items, list):
                warnings.append(f"分类 [{raw_name or index}] 的 items 不是数组，已忽略。")
                continue

            if raw_name in color_map:
                target_name = raw_name
            else:
                target_name = channel.fallback_category
                warnings.append(
                    f"未知分类 [{raw_name or '<empty>'}]，已归并到兜底分类 [{target_name}]。"
                )

            for item in raw_items:
                if not isinstance(item, dict):
                    continue
                title = str(item.get("title", "")).strip()
                url = str(item.get("url", "")).strip()
                if not title or not url:
                    continue
                grouped_items[target_name].append(
                    {
                        "title": title,
                        "source": str(item.get("source", "")).strip() or "未知信源",
                        "summary": str(item.get("summary", "")).strip(),
                        "url": url,
                    }
                )

        normalized_categories = [
            {
                "name": cat.name,
                "color": cat.color,
                "items": grouped_items[cat.name],
            }
            for cat in channel.categories
            if grouped_items[cat.name]
        ]

        if not normalized_categories:
            raise ValueError(
                f"频道 [{channel.id}] 清洗后有效资讯条数为 0，拒绝覆盖旧版 Digest。"
            )

        return {
            "date": today.isoformat(),
            "weekday": weekday,
            "headline": headline.strip(),
            "categories": normalized_categories,
        }

    def _write_json_atomically(self, out_path: Path, digest: dict) -> None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")
        tmp_path.write_text(json.dumps(digest, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_path.replace(out_path)
