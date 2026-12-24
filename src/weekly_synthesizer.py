"""Deep module synthesizing a Sunday WeeklyBrief from up to 7 days of InspirationArchive."""

from __future__ import annotations

import datetime
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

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
from src.inspiration_synthesizer import INSPIRATIONS_HISTORY_FILENAME

WEEKLY_BRIEF_FILENAME = "weekly_brief.json"
DEFAULT_WEEKLY_LOOKBACK_DAYS = 7
MIN_WEEKLY_ARCHIVE_DAYS = 2
SUNDAY_WEEKDAY = 6


@dataclass(frozen=True)
class WeeklyResult:
    output_path: Path | None
    generated: bool
    skipped_reason: str | None = None
    source_days: int = 0
    theme_count: int = 0
    warnings: tuple[str, ...] = field(default_factory=tuple)


class WeeklySynthesizer:
    """Deep module turning recent InspirationArchive entries into a validated Sunday WeeklyBrief."""

    def __init__(
        self,
        summarizer: Summarizer,
        data_dir: Path = Path("public/data"),
        retry_attempts: int = DEFAULT_RETRY_ATTEMPTS,
        retry_wait_seconds: float = DEFAULT_RETRY_WAIT_SECONDS,
        sleep_fn: Callable[[float], None] = time.sleep,
        now_fn: Callable[[], datetime.datetime] = default_beijing_now,
        lookback_days: int = DEFAULT_WEEKLY_LOOKBACK_DAYS,
        min_days: int = MIN_WEEKLY_ARCHIVE_DAYS,
    ) -> None:
        self._summarizer = summarizer
        self._data_dir = Path(data_dir)
        self._retry_attempts = retry_attempts
        self._retry_wait_seconds = retry_wait_seconds
        self._sleep_fn = sleep_fn
        self._now_fn = now_fn
        self._lookback_days = max(2, lookback_days)
        self._min_days = max(1, min_days)

    def synthesize(self, force: bool = False) -> WeeklyResult:
        now = self._now_fn().astimezone(BEIJING_TZ)
        today = now.date()
        weekday = WEEKDAYS_ZH[today.weekday()]

        if not force and today.weekday() != SUNDAY_WEEKDAY:
            return WeeklyResult(
                output_path=None,
                generated=False,
                skipped_reason=f"今天是 {weekday}（非周日），跳过周报复盘合成。",
            )

        warnings: list[str] = []
        recent_entries = self._load_recent_archive_entries(warnings)
        if len(recent_entries) < self._min_days:
            return WeeklyResult(
                output_path=None,
                generated=False,
                skipped_reason=(
                    f"灵感历史档案不足 {self._min_days} 天（当前 {len(recent_entries)} 天），跳过周报复盘合成。"
                ),
                source_days=len(recent_entries),
                warnings=tuple(warnings),
            )

        dates = sorted(str(entry["date"]).strip() for entry in recent_entries)
        period_start, period_end = dates[0], dates[-1]
        focus_profile = load_focus_profile(self._data_dir, warnings)

        prompt = self._build_prompt(
            recent_entries,
            today,
            weekday,
            period_start,
            period_end,
            focus_profile=focus_profile,
        )
        raw_payload = self._summarize_with_retry(prompt)
        brief = self._normalize_brief(
            raw_payload, today, weekday, period_start, period_end, len(recent_entries), warnings
        )

        out_path = self._data_dir / WEEKLY_BRIEF_FILENAME
        self._write_json_atomically(out_path, brief)

        return WeeklyResult(
            output_path=out_path,
            generated=True,
            source_days=len(recent_entries),
            theme_count=len(brief["themes"]),
            warnings=tuple(warnings),
        )

    def _load_recent_archive_entries(self, warnings: list[str]) -> list[dict]:
        path = self._data_dir / INSPIRATIONS_HISTORY_FILENAME
        if not path.exists():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            entries = raw.get("entries") if isinstance(raw, dict) else None
            if not isinstance(entries, list):
                warnings.append(f"灵感历史归档格式异常（{path.name}），跳过周报合成。")
                return []

            valid: list[dict] = []
            for entry in entries:
                if (
                    isinstance(entry, dict)
                    and isinstance(entry.get("date"), str)
                    and entry["date"].strip()
                    and isinstance(entry.get("sparks"), list)
                    and entry["sparks"]
                ):
                    valid.append(entry)

            valid.sort(key=lambda e: str(e.get("date", "")), reverse=True)
            return valid[: self._lookback_days]
        except Exception as exc:  # noqa: BLE001 - never crash weekly synthesis on corrupt archive
            warnings.append(f"读取灵感历史归档失败，已跳过周报合成：{exc}")
            return []

    def _build_prompt(
        self,
        recent_entries: Sequence[dict],
        today: datetime.date,
        weekday: str,
        period_start: str,
        period_end: str,
        focus_profile: FocusProfile | None = None,
    ) -> str:
        compact_history = []
        for entry in recent_entries:
            sparks = [
                {
                    "lensLabel": s.get("lensLabel", ""),
                    "title": s.get("title", ""),
                    "oneLiner": s.get("oneLiner", ""),
                    "insight": s.get("insight", ""),
                }
                for s in entry.get("sparks", [])
                if isinstance(s, dict) and s.get("title")
            ]
            compact_history.append(
                {
                    "date": entry.get("date", ""),
                    "weekday": entry.get("weekday", ""),
                    "intro": entry.get("intro", ""),
                    "sparks": sparks,
                }
            )

        focus_block = focus_profile.to_prompt_block(target="weekly") if focus_profile else ""
        history_json = json.dumps(compact_history, ensure_ascii=False)
        return (
            "你是一位擅长发现跨天弱信号与深层趋势的资深策展人。\n"
            f"请通读最近 {len(compact_history)} 天（{period_start} 至 {period_end}）的每日灵感记录，\n"
            "不要复述单日新闻，而是提炼一份高密度的「本周灵感复盘（WeeklyBrief）」：\n"
            f"{focus_block}\n"
            "要求：\n"
            "1. headline：1 句话点出本周最值得记住的跨界主线（36字以内）。\n"
            "2. themes：严格提炼 3 条「本周跨界暗线」，每条包含：\n"
            "   - title：锋利的主题标题（20字以内）\n"
            "   - signal：指出本周哪几天的哪些信号在形成共振（80字以内）\n"
            "   - implication：对产品、工作流或个人创作的一句底层启示（70字以内）\n"
            "   - relatedDates：关联日期数组（如 [\"2026-12-21\", \"2026-12-24\"]）\n"
            "3. weekendProject：设计 1 个周末 2 小时内可以做出可见成果的微实验，包含：\n"
            "   - title：微实验名称（22字以内）\n"
            "   - goal：完成后能拿到什么具体产出（50字以内）\n"
            "   - steps：3-4 步极简动手步骤（字符串数组）\n"
            "   - starterPrompt：一段可以直接复制发给 AI 立刻开干的启动 Prompt（120-220字）\n"
            "4. 仅输出合法 JSON，结构如下：\n"
            "{\n"
            f'  "date": "{today.isoformat()}",\n'
            f'  "weekday": "{weekday}",\n'
            f'  "periodStart": "{period_start}",\n'
            f'  "periodEnd": "{period_end}",\n'
            '  "headline": "...",\n'
            '  "themes": [\n'
            "    {\n"
            '      "title": "...",\n'
            '      "signal": "...",\n'
            '      "implication": "...",\n'
            '      "relatedDates": ["YYYY-MM-DD"]\n'
            "    }\n"
            "  ],\n"
            '  "weekendProject": {\n'
            '    "title": "...",\n'
            '    "goal": "...",\n'
            '    "steps": ["步骤 1", "步骤 2", "步骤 3"],\n'
            '    "starterPrompt": "..."\n'
            "  }\n"
            "}\n\n"
            f"近 {len(compact_history)} 天灵感档案：\n{history_json}\n"
        )

    def _summarize_with_retry(self, prompt: str) -> dict:
        max_retries = 0 if getattr(self._summarizer, "handles_retries", False) else self._retry_attempts
        for attempt in range(1, max_retries + 2):
            try:
                raw_text = self._summarizer.summarize(prompt)
                parsed = json.loads(raw_text)
                if not isinstance(parsed, dict):
                    raise ValueError("LLM 返回的周报顶层 JSON 必须是对象。")
                return parsed
            except Exception as exc:
                if attempt > max_retries or not _is_transient_error(exc):
                    raise
                print(f"⚠️ [weekly] 第 {attempt} 次调用 Summarizer 失败：{exc}")
                print(
                    f"   {self._retry_wait_seconds} 秒后重试，最多重试 {max_retries} 次"
                )
                self._sleep_fn(self._retry_wait_seconds)
        raise RuntimeError("周报复盘合成重试耗尽。")

    def _normalize_brief(
        self,
        raw_payload: dict,
        today: datetime.date,
        weekday: str,
        period_start: str,
        period_end: str,
        source_days: int,
        warnings: list[str],
    ) -> dict:
        raw_themes = raw_payload.get("themes")
        if not isinstance(raw_themes, list):
            raise ValueError("WeeklyBrief 缺少有效的 themes 数组。")

        themes: list[dict] = []
        for idx, raw_theme in enumerate(raw_themes):
            if not isinstance(raw_theme, dict):
                warnings.append(f"themes[{idx}] 不是对象，已忽略。")
                continue
            title = str(raw_theme.get("title", "")).strip()
            signal = str(raw_theme.get("signal", "")).strip()
            implication = str(raw_theme.get("implication", "")).strip()
            if not title or not (signal or implication):
                continue
            raw_dates = raw_theme.get("relatedDates")
            related_dates = [
                str(d).strip()
                for d in (raw_dates if isinstance(raw_dates, list) else [])
                if str(d).strip()
            ]
            themes.append(
                {
                    "title": title,
                    "signal": signal,
                    "implication": implication,
                    "relatedDates": related_dates,
                }
            )

        if not themes:
            raise ValueError("清洗后有效周报暗线为 0，拒绝覆盖旧版 weekly_brief.json。")

        raw_project = raw_payload.get("weekendProject")
        project_dict = raw_project if isinstance(raw_project, dict) else {}
        project_title = str(project_dict.get("title", "")).strip()
        project_goal = str(project_dict.get("goal", "")).strip()
        raw_steps = project_dict.get("steps")
        steps = [
            str(s).strip()
            for s in (raw_steps if isinstance(raw_steps, list) else [])
            if str(s).strip()
        ]
        starter_prompt = str(project_dict.get("starterPrompt", "")).strip()

        weekend_project = (
            {
                "title": project_title,
                "goal": project_goal,
                "steps": steps,
                "starterPrompt": starter_prompt,
            }
            if project_title
            else None
        )

        headline = (
            str(raw_payload.get("headline", "")).strip()
            or f"{period_start} 至 {period_end} 跨界信号复盘"
        )
        return {
            "date": today.isoformat(),
            "weekday": weekday,
            "periodStart": period_start,
            "periodEnd": period_end,
            "sourceDays": source_days,
            "headline": headline,
            "themes": themes,
            "weekendProject": weekend_project,
        }

    def _write_json_atomically(self, out_path: Path, payload: dict) -> None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_path.replace(out_path)
