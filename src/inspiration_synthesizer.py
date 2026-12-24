"""Deep module synthesizing cross-channel InspirationBriefs and rolling InspirationArchive from active Channel Digests."""

from __future__ import annotations

import datetime
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from src.channels import ChannelSpec
from src.digest_pipeline import (
    BEIJING_TZ,
    DEFAULT_RETRY_ATTEMPTS,
    DEFAULT_RETRY_WAIT_SECONDS,
    WEEKDAYS_ZH,
    Summarizer,
    _is_transient_error,
    default_beijing_now,
)
from src.focus_profile import FocusProfile, load_focus_profile

INSPIRATIONS_FILENAME = "inspirations.json"
INSPIRATIONS_HISTORY_FILENAME = "inspirations_history.json"
DEFAULT_ARCHIVE_DAYS = 14
DEFAULT_DEDUP_LOOKBACK_DAYS = 5


@dataclass(frozen=True)
class LensSpec:
    id: str
    label: str
    color: str
    guidance: str


LENSES: tuple[LensSpec, ...] = (
    LensSpec(
        id="cross_pollination",
        label="⚡ 跨界碰撞",
        color="#2563EB",
        guidance="强制把不同频道（例如 AI 与 电商详情页）或两条看似无关的资讯机制组合在一起，撞出一个具体的新玩法。",
    ),
    LensSpec(
        id="ready_to_use",
        label="🛠 拿来即用",
        color="#059669",
        guidance="挑今天最值得立刻动手的信号，转化成一个今天就能试的效率工作流、小工具或方法论。",
    ),
    LensSpec(
        id="contrarian",
        label="🤔 反常识一问",
        color="#D97706",
        guidance="抓住今天最具争议、反直觉或被多数人忽略的底层变化，抛出一个让人停下来思考 10 秒的问题与视角。",
    ),
    LensSpec(
        id="wild_spark",
        label="🌌 自由发散",
        color="#7C3AED",
        guidance="完全不限职业与行业类目（产品、内容创作、视觉美学、生活方式皆可），给一个纯粹激发好奇心的延伸脑洞。",
    ),
)

LENS_BY_ID: dict[str, LensSpec] = {lens.id: lens for lens in LENSES}
LENS_BY_LABEL: dict[str, LensSpec] = {lens.label: lens for lens in LENSES}


@dataclass(frozen=True)
class InspirationResult:
    output_path: Path
    source_channels: tuple[str, ...]
    spark_count: int
    warnings: tuple[str, ...] = field(default_factory=tuple)
    archive_path: Path | None = None
    archived_days: int = 0


class InspirationSynthesizer:
    """Deep module turning Channel Digests into a validated InspirationBrief and rolling InspirationArchive."""

    def __init__(
        self,
        summarizer: Summarizer,
        data_dir: Path = Path("public/data"),
        retry_attempts: int = DEFAULT_RETRY_ATTEMPTS,
        retry_wait_seconds: float = DEFAULT_RETRY_WAIT_SECONDS,
        sleep_fn: Callable[[float], None] = time.sleep,
        now_fn: Callable[[], datetime.datetime] = default_beijing_now,
        archive_days: int = DEFAULT_ARCHIVE_DAYS,
        dedup_lookback_days: int = DEFAULT_DEDUP_LOOKBACK_DAYS,
    ) -> None:
        self._summarizer = summarizer
        self._data_dir = Path(data_dir)
        self._retry_attempts = retry_attempts
        self._retry_wait_seconds = retry_wait_seconds
        self._sleep_fn = sleep_fn
        self._now_fn = now_fn
        self._archive_days = max(1, archive_days)
        self._dedup_lookback_days = max(0, dedup_lookback_days)

    def synthesize(self, channels: Sequence[ChannelSpec]) -> InspirationResult:
        warnings: list[str] = []
        channel_summaries = self._load_source_digests(channels, warnings)
        if not channel_summaries:
            raise RuntimeError("没有任何可用的频道 Digest，已熔断灵感合成并保留旧版 inspirations.json。")

        now = self._now_fn().astimezone(BEIJING_TZ)
        today = now.date()
        weekday = WEEKDAYS_ZH[today.weekday()]

        archive_entries = self._load_archive(warnings)
        recent_sparks = self._extract_recent_sparks(archive_entries, today.isoformat())
        focus_profile = load_focus_profile(self._data_dir, warnings)

        prompt = self._build_prompt(
            channel_summaries,
            today,
            weekday,
            recent_sparks=recent_sparks,
            focus_profile=focus_profile,
        )
        raw_payload = self._summarize_with_retry(prompt)
        brief = self._normalize_brief(raw_payload, today, weekday, warnings)

        out_path = self._data_dir / INSPIRATIONS_FILENAME
        self._write_json_atomically(out_path, brief)

        updated_entries = self._merge_archive_entries(archive_entries, brief)
        archive_path = self._data_dir / INSPIRATIONS_HISTORY_FILENAME
        archive_payload = {
            "updatedAt": today.isoformat(),
            "maxDays": self._archive_days,
            "entries": updated_entries,
        }
        self._write_json_atomically(archive_path, archive_payload)

        return InspirationResult(
            output_path=out_path,
            source_channels=tuple(entry["channelId"] for entry in channel_summaries),
            spark_count=len(brief["sparks"]),
            warnings=tuple(warnings),
            archive_path=archive_path,
            archived_days=len(updated_entries),
        )

    def _load_archive(self, warnings: list[str]) -> list[dict]:
        path = self._data_dir / INSPIRATIONS_HISTORY_FILENAME
        if not path.exists():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            entries = raw.get("entries") if isinstance(raw, dict) else None
            if not isinstance(entries, list):
                warnings.append(f"灵感历史归档格式异常（{path.name}），已忽略旧归档并重建。")
                return []
            valid: list[dict] = []
            for entry in entries:
                if (
                    isinstance(entry, dict)
                    and isinstance(entry.get("date"), str)
                    and entry["date"].strip()
                    and isinstance(entry.get("sparks"), list)
                ):
                    valid.append(entry)
            return valid
        except Exception as exc:  # noqa: BLE001 - never block synthesis on corrupt archive
            warnings.append(f"灵感历史归档读取失败，已忽略旧归档并重建：{exc}")
            return []

    def _extract_recent_sparks(
        self, archive_entries: Sequence[dict], today_iso: str
    ) -> list[dict]:
        if self._dedup_lookback_days <= 0:
            return []
        prior_entries = sorted(
            (e for e in archive_entries if str(e.get("date", "")).strip() != today_iso),
            key=lambda e: str(e.get("date", "")),
            reverse=True,
        )[: self._dedup_lookback_days]

        recent: list[dict] = []
        for entry in prior_entries:
            entry_date = str(entry.get("date", "")).strip()
            for spark in entry.get("sparks", []):
                if not isinstance(spark, dict):
                    continue
                title = str(spark.get("title", "")).strip()
                if title:
                    recent.append(
                        {
                            "date": entry_date,
                            "lensLabel": str(spark.get("lensLabel", "")).strip() or "✦ 灵感",
                            "title": title,
                        }
                    )
        return recent

    def _merge_archive_entries(
        self, existing_entries: Sequence[dict], new_brief: dict
    ) -> list[dict]:
        by_date: dict[str, dict] = {}
        for entry in existing_entries:
            date_key = str(entry.get("date", "")).strip()
            if date_key:
                by_date[date_key] = entry
        by_date[new_brief["date"]] = new_brief
        ordered = [by_date[key] for key in sorted(by_date.keys(), reverse=True)]
        return ordered[: self._archive_days]

    def _load_source_digests(
        self, channels: Sequence[ChannelSpec], warnings: list[str]
    ) -> list[dict]:
        loaded: list[dict] = []
        for channel in channels:
            path = self._data_dir / channel.output_filename
            if not path.exists():
                warnings.append(f"灵感输入跳过 [{channel.id}]：未找到 {path.name}")
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                items = []
                for cat in data.get("categories", []):
                    for item in cat.get("items", []):
                        if isinstance(item, dict) and item.get("title"):
                            items.append(
                                {
                                    "category": cat.get("name", ""),
                                    "title": item.get("title", ""),
                                    "source": item.get("source", ""),
                                    "summary": item.get("summary", ""),
                                    "url": item.get("url", ""),
                                }
                            )
                if not items:
                    warnings.append(f"灵感输入跳过 [{channel.id}]：无有效条目")
                    continue
                loaded.append(
                    {
                        "channelId": channel.id,
                        "channelName": channel.display_name,
                        "headline": data.get("headline", ""),
                        "items": items,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"灵感输入跳过 [{channel.id}]：{exc}")
        return loaded

    def _build_prompt(
        self,
        channel_summaries: Sequence[dict],
        today: datetime.date,
        weekday: str,
        recent_sparks: Sequence[dict] = (),
        focus_profile: FocusProfile | None = None,
    ) -> str:
        lens_rules = "\n".join(
            f'- lens="{lens.id}" ({lens.label}): {lens.guidance}' for lens in LENSES
        )
        dedup_block = ""
        if recent_sparks:
            lines = "\n".join(
                f"- [{item['date']}] {item['lensLabel']}：{item['title']}"
                for item in recent_sparks
            )
            dedup_block = (
                "\n跨天去重约束（最近几期已经写过的角度，禁止重复，请切换全新切入点或换用其他资讯组合）：\n"
                f"{lines}\n"
            )

        focus_block = focus_profile.to_prompt_block(target="daily") if focus_profile else ""

        source_json = json.dumps(list(channel_summaries), ensure_ascii=False)
        return (
            "你是一位极具洞察力的跨界创意策展人。请阅读下方今天各频道的真实资讯，\n"
            "不要复述新闻，而是为读者提炼 4 张高浓度「今日灵感卡（Spark）」，每张对应一个固定思维透镜：\n"
            f"{lens_rules}\n"
            f"{dedup_block}"
            f"{focus_block}\n"
            "要求：\n"
            "1. 严格输出 4 条 sparks，分别覆盖上述 4 个 lens ID。\n"
            "2. title 简短有锋芒（22字以内）；one_liner 为 1 句适合放进早报邮件顶部的浓缩启发（45字以内）。\n"
            "3. insight 用 2-3 句讲清底层可迁移逻辑（110字以内），禁止空泛套话。\n"
            "4. experiment 给出一个 15 分钟内可验证的最小动作或思考实验（70字以内）。\n"
            "5. sources 列出 1-2 条实际触发该灵感的原资讯（保留原文 title、channel 名称和 url）。\n"
            "6. 仅输出合法 JSON，结构如下：\n"
            "{\n"
            f'  "date": "{today.isoformat()}",\n'
            f'  "weekday": "{weekday}",\n'
            '  "intro": "一句话点出今天最值得停下来想一想的跨界信号",\n'
            '  "sparks": [\n'
            "    {\n"
            '      "lens": "cross_pollination",\n'
            '      "title": "...",\n'
            '      "one_liner": "...",\n'
            '      "insight": "...",\n'
            '      "experiment": "...",\n'
            '      "sources": [{"title": "...", "channel": "AI 日报", "url": "https://..."}]\n'
            "    }\n"
            "  ]\n"
            "}\n\n"
            f"今日各频道资讯：\n{source_json}\n"
        )

    def _summarize_with_retry(self, prompt: str) -> dict:
        max_retries = 0 if getattr(self._summarizer, "handles_retries", False) else self._retry_attempts
        for attempt in range(1, max_retries + 2):
            try:
                raw_text = self._summarizer.summarize(prompt)
                parsed = json.loads(raw_text)
                if not isinstance(parsed, dict):
                    raise ValueError("LLM 返回的灵感顶层 JSON 必须是对象。")
                return parsed
            except Exception as exc:
                if attempt > max_retries or not _is_transient_error(exc):
                    raise
                print(f"⚠️ [inspirations] 第 {attempt} 次调用 Summarizer 失败：{exc}")
                print(
                    f"   {self._retry_wait_seconds} 秒后重试，最多重试 {max_retries} 次"
                )
                self._sleep_fn(self._retry_wait_seconds)
        raise RuntimeError("灵感合成重试耗尽。")

    def _normalize_brief(
        self,
        raw_payload: dict,
        today: datetime.date,
        weekday: str,
        warnings: list[str],
    ) -> dict:
        raw_sparks = raw_payload.get("sparks")
        if not isinstance(raw_sparks, list):
            raise ValueError("InspirationBrief 缺少有效的 sparks 数组。")

        normalized_sparks: list[dict] = []
        for idx, raw_spark in enumerate(raw_sparks):
            if not isinstance(raw_spark, dict):
                warnings.append(f"sparks[{idx}] 不是对象，已忽略。")
                continue

            title = str(raw_spark.get("title", "")).strip()
            insight = str(raw_spark.get("insight", "")).strip()
            if not title or not insight:
                continue

            raw_lens = str(raw_spark.get("lens", "")).strip()
            lens_spec = LENS_BY_ID.get(raw_lens) or LENS_BY_LABEL.get(raw_lens)
            if lens_spec is None:
                lens_spec = LENSES[min(len(normalized_sparks), len(LENSES) - 1)]
                warnings.append(f"未知透镜 [{raw_lens or '<empty>'}]，已对齐至 [{lens_spec.label}]。")

            one_liner = str(raw_spark.get("one_liner", "")).strip() or insight[:45]
            experiment = str(raw_spark.get("experiment", "")).strip()

            sources = []
            raw_sources = raw_spark.get("sources")
            if isinstance(raw_sources, list):
                for src in raw_sources:
                    if not isinstance(src, dict):
                        continue
                    src_title = str(src.get("title", "")).strip()
                    src_url = str(src.get("url", "")).strip()
                    if src_title and src_url:
                        sources.append(
                            {
                                "title": src_title,
                                "channel": str(src.get("channel", "")).strip() or "情报源",
                                "url": src_url,
                            }
                        )

            normalized_sparks.append(
                {
                    "lens": lens_spec.id,
                    "lensLabel": lens_spec.label,
                    "color": lens_spec.color,
                    "title": title,
                    "oneLiner": one_liner,
                    "insight": insight,
                    "experiment": experiment,
                    "sources": sources,
                }
            )

        if not normalized_sparks:
            raise ValueError("清洗后有效 Spark 条数为 0，拒绝覆盖旧版 inspirations.json。")

        intro = str(raw_payload.get("intro", "")).strip() or "从今日跨频道情报中提炼的 4 个思维切入点"
        return {
            "date": today.isoformat(),
            "weekday": weekday,
            "intro": intro,
            "sparks": normalized_sparks,
        }

    def _write_json_atomically(self, out_path: Path, payload: dict) -> None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_path.replace(out_path)
