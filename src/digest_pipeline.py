"""Deep module for fetching, deduplicating, summarizing, normalizing, and writing Channel Digests and FeedHealthReport."""

from __future__ import annotations

import datetime
import json
import random
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol, Sequence

from src.channels import ChannelSpec, FeedSpec

BEIJING_TZ = datetime.timezone(datetime.timedelta(hours=8))
WEEKDAYS_ZH = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")

FEED_HEALTH_FILENAME = "feed_health.json"
SEEN_URLS_FILENAME = "seen_urls.json"
SEEN_URL_RETENTION_DAYS = 7

DEFAULT_MODEL = "gemini-3.5-flash-lite"
DEFAULT_MIN_INTERVAL_SECONDS = 5.0
DEFAULT_RETRY_ATTEMPTS = 3
DEFAULT_RETRY_WAIT_SECONDS = 10.0
DEFAULT_RETRY_JITTER_MAX_SECONDS = 2.0

TRANSIENT_STATUS_CODES = frozenset({408, 429, 500, 502, 503, 504})
TRANSIENT_ERROR_KEYWORDS = (
    "503",
    "unavailable",
    "overloaded",
    "rate limit",
    "resource_exhausted",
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
class FeedHealthEntry:
    channel_id: str
    feed_name: str
    url: str
    status: str  # "ok" | "empty" | "error"
    article_count: int
    duration_ms: int
    error: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "channelId": self.channel_id,
            "feedName": self.feed_name,
            "url": self.url,
            "status": self.status,
            "articleCount": self.article_count,
            "durationMs": self.duration_ms,
            "error": self.error,
        }


@dataclass(frozen=True)
class DigestResult:
    channel_id: str
    output_path: Path
    article_count: int
    item_count: int
    warnings: tuple[str, ...] = field(default_factory=tuple)
    feed_health: tuple[FeedHealthEntry, ...] = field(default_factory=tuple)
    skipped_unchanged: bool = False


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


def parse_fallback_models(raw: str | None) -> tuple[str, ...]:
    """Parse comma- or semicolon-separated fallback model names from env."""
    if not raw:
        return ()
    seen: set[str] = set()
    models: list[str] = []
    for token in re.split(r"[,;\s]+", raw.strip()):
        cleaned = token.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            models.append(cleaned)
    return tuple(models)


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


class GeminiSummarizer:
    """Production Summarizer with pacing, exponential backoff + jitter, and fallback models."""

    handles_retries: bool = True

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        temperature: float = 0.2,
        fallback_models: Sequence[str] = (),
        min_interval_seconds: float = DEFAULT_MIN_INTERVAL_SECONDS,
        retry_attempts: int = DEFAULT_RETRY_ATTEMPTS,
        retry_wait_seconds: float = DEFAULT_RETRY_WAIT_SECONDS,
        jitter_max_seconds: float = DEFAULT_RETRY_JITTER_MAX_SECONDS,
        sleep_fn: Callable[[float], None] = time.sleep,
        clock_fn: Callable[[], float] = time.monotonic,
        rand_fn: Callable[[], float] = random.random,
        invoke_fn: Callable[[str, str], str] | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._temperature = temperature
        self._fallback_models = tuple(
            m for m in fallback_models if m and m != model
        )
        self._min_interval_seconds = max(0.0, float(min_interval_seconds))
        self._retry_attempts = max(0, int(retry_attempts))
        self._retry_wait_seconds = max(0.0, float(retry_wait_seconds))
        self._jitter_max_seconds = max(0.0, float(jitter_max_seconds))
        self._sleep_fn = sleep_fn
        self._clock_fn = clock_fn
        self._rand_fn = rand_fn
        self._invoke_fn = invoke_fn
        self._last_call_at: float | None = None
        self.last_model_used: str = model

    def _default_invoke(self, model: str, prompt: str) -> str:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self._api_key)
        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=self._temperature,
            ),
        )
        return response.text

    def _pace_if_needed(self) -> None:
        if self._min_interval_seconds <= 0 or self._last_call_at is None:
            return
        elapsed = self._clock_fn() - self._last_call_at
        remaining = self._min_interval_seconds - elapsed
        if remaining > 0:
            self._sleep_fn(remaining)

    def summarize(self, prompt: str) -> str:
        caller = self._invoke_fn or self._default_invoke
        candidate_models = (self._model, *self._fallback_models)
        last_exc: Exception | None = None

        for model_index, model_name in enumerate(candidate_models):
            for attempt in range(1, self._retry_attempts + 2):
                self._pace_if_needed()
                try:
                    self._last_call_at = self._clock_fn()
                    result = caller(model_name, prompt)
                    self.last_model_used = model_name
                    return result
                except Exception as exc:
                    last_exc = exc
                    if not _is_transient_error(exc):
                        raise
                    if attempt <= self._retry_attempts:
                        backoff = self._retry_wait_seconds * (2 ** (attempt - 1))
                        jitter = self._rand_fn() * self._jitter_max_seconds
                        wait_seconds = round(backoff + jitter, 2)
                        print(
                            f"⚠️ [{model_name}] 第 {attempt} 次调用失败（限流/临时错误）：{exc}"
                        )
                        print(
                            f"   指数退避 {wait_seconds}s 后重试（最多重试 {self._retry_attempts} 次）"
                        )
                        self._sleep_fn(wait_seconds)
                    elif model_index + 1 < len(candidate_models):
                        next_model = candidate_models[model_index + 1]
                        print(
                            f"🔁 [{model_name}] 瞬时重试已耗尽，自动降级至备用模型 [{next_model}]"
                        )
                    else:
                        raise

        if last_exc is not None:
            raise last_exc
        raise RuntimeError("GeminiSummarizer 未配置可用模型。")


def default_beijing_now() -> datetime.datetime:
    return datetime.datetime.now(BEIJING_TZ)


def build_feed_health_report(
    entries: Sequence[FeedHealthEntry],
    now_fn: Callable[[], datetime.datetime] = default_beijing_now,
    channel_statuses: dict[str, str] | None = None,
) -> dict[str, object]:
    now = now_fn().astimezone(BEIJING_TZ)
    ok_count = sum(1 for e in entries if e.status == "ok")
    empty_count = sum(1 for e in entries if e.status == "empty")
    error_count = sum(1 for e in entries if e.status == "error")
    report: dict[str, object] = {
        "checkedAt": now.isoformat(timespec="seconds"),
        "summary": {
            "total": len(entries),
            "ok": ok_count,
            "empty": empty_count,
            "error": error_count,
        },
        "feeds": [entry.to_dict() for entry in entries],
    }
    if channel_statuses:
        report["channels"] = dict(channel_statuses)
    return report


def write_feed_health_report(
    output_dir: Path,
    entries: Sequence[FeedHealthEntry],
    now_fn: Callable[[], datetime.datetime] = default_beijing_now,
    channel_statuses: dict[str, str] | None = None,
) -> Path:
    report = build_feed_health_report(
        entries,
        now_fn=now_fn,
        channel_statuses=channel_statuses,
    )
    out_path = Path(output_dir) / FEED_HEALTH_FILENAME
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(out_path)
    return out_path


class DigestPipeline:
    """Deep module turning Channel specs into validated Digests, SeenUrlStore, and FeedHealthReport."""

    def __init__(
        self,
        feed_fetcher: FeedFetcher,
        summarizer: Summarizer,
        output_dir: Path = Path("public/data"),
        retry_attempts: int = DEFAULT_RETRY_ATTEMPTS,
        retry_wait_seconds: float = DEFAULT_RETRY_WAIT_SECONDS,
        sleep_fn: Callable[[float], None] = time.sleep,
        now_fn: Callable[[], datetime.datetime] = default_beijing_now,
        ignore_seen: bool = False,
        seen_retention_days: int = SEEN_URL_RETENTION_DAYS,
    ) -> None:
        self._feed_fetcher = feed_fetcher
        self._summarizer = summarizer
        self._output_dir = Path(output_dir)
        self._retry_attempts = retry_attempts
        self._retry_wait_seconds = retry_wait_seconds
        self._sleep_fn = sleep_fn
        self._now_fn = now_fn
        self._ignore_seen = ignore_seen
        self._seen_retention_days = max(1, int(seen_retention_days))
        self._last_health_entries: list[FeedHealthEntry] = []

    @property
    def last_feed_health(self) -> tuple[FeedHealthEntry, ...]:
        return tuple(self._last_health_entries)

    def run_channel(self, channel: ChannelSpec) -> DigestResult:
        warnings: list[str] = []
        health_entries: list[FeedHealthEntry] = []
        articles = self._collect_articles(channel, warnings, health_entries)
        self._last_health_entries = list(health_entries)

        if not articles:
            raise RuntimeError(
                f"频道 [{channel.id}] 未抓取到任何 RawArticle，已熔断并保留旧版 Digest。"
            )

        now = self._now_fn().astimezone(BEIJING_TZ)
        today = now.date()
        weekday = WEEKDAYS_ZH[today.weekday()]
        out_path = self._output_dir / channel.output_filename

        seen_store = self._load_seen_urls(today, warnings)
        channel_seen = seen_store.get(channel.id, {})

        fresh_articles = self._filter_fresh_articles(
            articles,
            seen_urls=set() if self._ignore_seen else set(channel_seen.keys()),
        )

        if not fresh_articles:
            if out_path.exists():
                warnings.append(
                    f"频道 [{channel.id}] 抓取的 {len(articles)} 条资讯近 {self._seen_retention_days} 天内均已处理，跳过 Gemini 调用并保留旧版 Digest。"
                )
                return DigestResult(
                    channel_id=channel.id,
                    output_path=out_path,
                    article_count=len(articles),
                    item_count=0,
                    warnings=tuple(warnings),
                    feed_health=tuple(health_entries),
                    skipped_unchanged=True,
                )
            fresh_articles = articles

        prompt = self._build_prompt(channel, fresh_articles, today, weekday)
        raw_payload = self._summarize_with_retry(channel.id, prompt)
        digest = self._normalize_digest(channel, raw_payload, today, weekday, warnings)

        self._write_json_atomically(out_path, digest)
        self._record_seen_urls(seen_store, channel.id, fresh_articles, today)

        item_count = sum(len(cat["items"]) for cat in digest["categories"])
        return DigestResult(
            channel_id=channel.id,
            output_path=out_path,
            article_count=len(fresh_articles),
            item_count=item_count,
            warnings=tuple(warnings),
            feed_health=tuple(health_entries),
            skipped_unchanged=False,
        )

    def run_channels(
        self, channels: Sequence[ChannelSpec]
    ) -> tuple[list[DigestResult], dict[str, Exception]]:
        results: list[DigestResult] = []
        errors: dict[str, Exception] = {}
        all_health: list[FeedHealthEntry] = []
        channel_statuses: dict[str, str] = {}

        for channel in channels:
            self._last_health_entries = []
            try:
                result = self.run_channel(channel)
                results.append(result)
                all_health.extend(result.feed_health)
                channel_statuses[channel.id] = (
                    "unchanged" if result.skipped_unchanged else "updated"
                )
            except Exception as exc:  # noqa: BLE001 - isolate failure per Channel
                errors[channel.id] = exc
                all_health.extend(self._last_health_entries)
                channel_statuses[channel.id] = "error"

        self._last_health_entries = all_health
        if all_health:
            write_feed_health_report(
                self._output_dir,
                all_health,
                now_fn=self._now_fn,
                channel_statuses=channel_statuses,
            )
        return results, errors

    def _load_seen_urls(
        self, today: datetime.date, warnings: list[str]
    ) -> dict[str, dict[str, str]]:
        seen_path = self._output_dir / SEEN_URLS_FILENAME
        if not seen_path.exists():
            return {}
        try:
            raw = json.loads(seen_path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"已读去重索引 {SEEN_URLS_FILENAME} 解析失败，已忽略并重建：{exc}")
            return {}

        channels_map = raw.get("channels") if isinstance(raw, dict) else None
        if not isinstance(channels_map, dict):
            return {}

        cutoff = today - datetime.timedelta(days=self._seen_retention_days)
        pruned: dict[str, dict[str, str]] = {}
        for channel_id, url_map in channels_map.items():
            if not isinstance(channel_id, str) or not isinstance(url_map, dict):
                continue
            kept: dict[str, str] = {}
            for url, date_str in url_map.items():
                if not isinstance(url, str) or not isinstance(date_str, str):
                    continue
                try:
                    seen_date = datetime.date.fromisoformat(date_str)
                except ValueError:
                    continue
                if seen_date >= cutoff:
                    kept[url] = date_str
            if kept:
                pruned[channel_id] = kept
        return pruned

    def _record_seen_urls(
        self,
        seen_store: dict[str, dict[str, str]],
        channel_id: str,
        articles: Sequence[RawArticle],
        today: datetime.date,
    ) -> None:
        channel_map = dict(seen_store.get(channel_id, {}))
        today_str = today.isoformat()
        for article in articles:
            if article.url:
                channel_map[article.url] = today_str
        seen_store[channel_id] = channel_map
        payload = {
            "retentionDays": self._seen_retention_days,
            "updatedAt": today_str,
            "channels": seen_store,
        }
        self._write_json_atomically(self._output_dir / SEEN_URLS_FILENAME, payload)

    @staticmethod
    def _filter_fresh_articles(
        articles: Sequence[RawArticle], seen_urls: set[str]
    ) -> list[RawArticle]:
        fresh: list[RawArticle] = []
        batch_seen: set[str] = set()
        for article in articles:
            url = article.url.strip()
            if url and (url in seen_urls or url in batch_seen):
                continue
            if url:
                batch_seen.add(url)
            fresh.append(article)
        return fresh

    def _collect_articles(
        self,
        channel: ChannelSpec,
        warnings: list[str],
        health_entries: list[FeedHealthEntry],
    ) -> list[RawArticle]:
        articles: list[RawArticle] = []
        for feed in channel.feeds:
            started = time.perf_counter()
            try:
                fetched = self._feed_fetcher.fetch(
                    feed,
                    limit=channel.limit_per_feed,
                    summary_char_limit=channel.summary_char_limit,
                )
            except Exception as exc:  # noqa: BLE001 - skip failed Feed and continue
                elapsed_ms = int((time.perf_counter() - started) * 1000)
                health_entries.append(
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
                warnings.append(f"Feed [{feed.name}] 抓取失败，已跳过：{exc}")
                continue

            elapsed_ms = int((time.perf_counter() - started) * 1000)
            if not fetched:
                health_entries.append(
                    FeedHealthEntry(
                        channel_id=channel.id,
                        feed_name=feed.name,
                        url=feed.url,
                        status="empty",
                        article_count=0,
                        duration_ms=elapsed_ms,
                    )
                )
                warnings.append(f"Feed [{feed.name}] 返回 0 条资讯，已跳过。")
                continue

            health_entries.append(
                FeedHealthEntry(
                    channel_id=channel.id,
                    feed_name=feed.name,
                    url=feed.url,
                    status="ok",
                    article_count=len(fetched),
                    duration_ms=elapsed_ms,
                )
            )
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
        max_retries = 0 if getattr(self._summarizer, "handles_retries", False) else self._retry_attempts
        for attempt in range(1, max_retries + 2):
            try:
                raw_text = self._summarizer.summarize(prompt)
                parsed = json.loads(raw_text)
                if not isinstance(parsed, dict):
                    raise ValueError("LLM 返回的顶层 JSON 必须是对象。")
                return parsed
            except Exception as exc:
                if attempt > max_retries or not _is_transient_error(exc):
                    raise
                wait_seconds = self._retry_wait_seconds * (2 ** (attempt - 1))
                print(f"⚠️ [{channel_id}] 第 {attempt} 次调用 Summarizer 失败：{exc}")
                print(
                    f"   {wait_seconds} 秒后重试，最多重试 {max_retries} 次"
                )
                self._sleep_fn(wait_seconds)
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
