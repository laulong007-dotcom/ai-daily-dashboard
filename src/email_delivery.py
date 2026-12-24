"""Deep module for loading Channel Digests, InspirationBrief, and optional Sunday WeeklyBrief, rendering the HTML newsletter, and sending via MailTransport."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, Sequence

from jinja2 import Environment, FileSystemLoader, select_autoescape

from src.channels import ChannelSpec
from src.inspiration_synthesizer import INSPIRATIONS_FILENAME
from src.weekly_synthesizer import WEEKLY_BRIEF_FILENAME

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = ROOT_DIR / "public" / "data"
DEFAULT_TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"

RESEND_ENDPOINT = "https://api.resend.com/emails"
DEFAULT_FROM = "AI Daily Digest <onboarding@resend.dev>"
REQUIRED_DIGEST_KEYS = ("date", "weekday", "headline", "categories")
MAX_SUBJECT_HEADLINE_CHARS = 60


@dataclass(frozen=True)
class EmailMessage:
    sender: str
    recipients: tuple[str, ...]
    subject: str
    html: str


@dataclass(frozen=True)
class DeliveryResult:
    subject: str
    recipients: tuple[str, ...]
    delivered_channels: tuple[str, ...]
    warnings: tuple[str, ...] = field(default_factory=tuple)
    transport_response: dict = field(default_factory=dict)


class MailTransport(Protocol):
    def send(self, message: EmailMessage) -> dict:
        """Dispatch an EmailMessage and return the transport response payload."""


class ResendTransport:
    """Production MailTransport adapter backed by the Resend HTTP API."""

    def __init__(self, api_key: str, endpoint: str = RESEND_ENDPOINT, timeout: float = 30.0) -> None:
        self._api_key = api_key
        self._endpoint = endpoint
        self._timeout = timeout

    def send(self, message: EmailMessage) -> dict:
        import requests

        payload = {
            "from": message.sender,
            "to": list(message.recipients),
            "subject": message.subject,
            "html": message.html,
        }
        response = requests.post(
            self._endpoint,
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=self._timeout,
        )

        if not response.ok:
            raise RuntimeError(
                f"Resend API 返回 {response.status_code}：{response.text[:500]}"
            )

        try:
            return response.json()
        except ValueError:
            return {"raw": response.text}


@dataclass(frozen=True)
class _DigestItem:
    title: str
    source: str
    summary: str
    url: str


@dataclass(frozen=True)
class _DigestCategory:
    name: str
    color: str
    items: tuple[_DigestItem, ...]


@dataclass(frozen=True)
class _ChannelDigest:
    channel_id: str
    display_name: str
    date: str
    weekday: str
    headline: str
    categories: tuple[_DigestCategory, ...]


@dataclass(frozen=True)
class _SparkSummary:
    lens_label: str
    color: str
    title: str
    one_liner: str


@dataclass(frozen=True)
class _WeeklyTheme:
    title: str
    signal: str
    implication: str
    related_dates: tuple[str, ...]


@dataclass(frozen=True)
class _WeekendProject:
    title: str
    goal: str
    steps: tuple[str, ...]


@dataclass(frozen=True)
class _WeeklyBriefSummary:
    date: str
    period_start: str
    period_end: str
    headline: str
    themes: tuple[_WeeklyTheme, ...]
    weekend_project: _WeekendProject | None


class EmailDelivery:
    """Deep module that loads Channel Digests, optional Sparks, and same-day Sunday WeeklyBrief, renders one HTML email, and sends it."""

    def __init__(
        self,
        transport: MailTransport,
        data_dir: Path = DEFAULT_DATA_DIR,
        template_dir: Path = DEFAULT_TEMPLATE_DIR,
        template_name: str = "email_template.html",
    ) -> None:
        self._transport = transport
        self._data_dir = Path(data_dir)
        self._template_dir = Path(template_dir)
        self._template_name = template_name

    def deliver(
        self,
        channels: Sequence[ChannelSpec],
        recipients: str | Sequence[str],
        dashboard_url: str,
        sender: str = DEFAULT_FROM,
    ) -> DeliveryResult:
        parsed_recipients = self._parse_recipients(recipients)
        clean_dashboard_url = dashboard_url.strip()
        if not clean_dashboard_url:
            raise ValueError("DASHBOARD_URL 不能为空")
        clean_sender = sender.strip() or DEFAULT_FROM

        warnings: list[str] = []
        sections = self._load_channel_digests(channels, warnings)
        if not sections:
            detail = "；".join(warnings) if warnings else "未提供任何 Channel"
            raise RuntimeError(f"所有频道的 Digest 均不可用，已中止发信：{detail}")

        sparks = self._load_optional_sparks(warnings)
        weekly_brief = self._load_matching_weekly_brief(sections[0].date, warnings)

        subject = self._build_subject(sections, has_weekly_brief=weekly_brief is not None)
        html = self._render_html(sections, sparks, weekly_brief, clean_dashboard_url)
        message = EmailMessage(
            sender=clean_sender,
            recipients=parsed_recipients,
            subject=subject,
            html=html,
        )
        transport_response = self._transport.send(message)

        return DeliveryResult(
            subject=subject,
            recipients=parsed_recipients,
            delivered_channels=tuple(section.channel_id for section in sections),
            warnings=tuple(warnings),
            transport_response=transport_response,
        )

    def _parse_recipients(self, raw: str | Sequence[str]) -> tuple[str, ...]:
        if isinstance(raw, str):
            parts = raw.replace(";", ",").split(",")
        else:
            parts = [str(item) for item in raw]
        recipients = tuple(addr.strip() for addr in parts if addr.strip())
        if not recipients:
            raise ValueError("TO_EMAIL 中没有有效的收件人地址")
        return recipients

    def _load_channel_digests(
        self, channels: Sequence[ChannelSpec], warnings: list[str]
    ) -> list[_ChannelDigest]:
        loaded: list[_ChannelDigest] = []
        for channel in channels:
            path = self._data_dir / channel.output_filename
            try:
                loaded.append(self._load_single_digest(channel, path))
            except Exception as exc:  # noqa: BLE001 - degrade per Channel
                warnings.append(f"频道 [{channel.id}] 跳过发信：{exc}")
        return loaded

    def _load_optional_sparks(self, warnings: list[str]) -> tuple[_SparkSummary, ...]:
        path = self._data_dir / INSPIRATIONS_FILENAME
        if not path.exists():
            return ()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            raw_sparks = raw.get("sparks") if isinstance(raw, dict) else None
            if not isinstance(raw_sparks, list):
                return ()
            sparks = tuple(
                _SparkSummary(
                    lens_label=str(item.get("lensLabel", "✦ 灵感")).strip(),
                    color=str(item.get("color", "#4F46E5")).strip() or "#4F46E5",
                    title=str(item.get("title", "")).strip(),
                    one_liner=str(item.get("oneLiner", item.get("insight", ""))).strip(),
                )
                for item in raw_sparks
                if isinstance(item, dict) and str(item.get("title", "")).strip()
            )
            return sparks
        except Exception as exc:  # noqa: BLE001 - never block email on optional sparks
            warnings.append(f"今日灵感模块加载失败，已跳过：{exc}")
            return ()

    def _load_matching_weekly_brief(
        self, primary_date: str, warnings: list[str]
    ) -> _WeeklyBriefSummary | None:
        path = self._data_dir / WEEKLY_BRIEF_FILENAME
        if not path.exists():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return None
            brief_date = str(raw.get("date", "")).strip()
            if not brief_date or brief_date != primary_date:
                return None

            raw_themes = raw.get("themes")
            if not isinstance(raw_themes, list):
                return None
            themes = tuple(
                _WeeklyTheme(
                    title=str(item.get("title", "")).strip(),
                    signal=str(item.get("signal", "")).strip(),
                    implication=str(item.get("implication", "")).strip(),
                    related_dates=tuple(
                        str(d).strip()
                        for d in (
                            item.get("relatedDates")
                            if isinstance(item.get("relatedDates"), list)
                            else ()
                        )
                        if str(d).strip()
                    ),
                )
                for item in raw_themes
                if isinstance(item, dict) and str(item.get("title", "")).strip()
            )
            if not themes:
                return None

            raw_proj = raw.get("weekendProject")
            weekend_project = None
            if isinstance(raw_proj, dict) and str(raw_proj.get("title", "")).strip():
                raw_steps = raw_proj.get("steps")
                weekend_project = _WeekendProject(
                    title=str(raw_proj.get("title", "")).strip(),
                    goal=str(raw_proj.get("goal", "")).strip(),
                    steps=tuple(
                        str(s).strip()
                        for s in (raw_steps if isinstance(raw_steps, list) else ())
                        if str(s).strip()
                    ),
                )

            return _WeeklyBriefSummary(
                date=brief_date,
                period_start=str(raw.get("periodStart", "")).strip(),
                period_end=str(raw.get("periodEnd", "")).strip(),
                headline=str(raw.get("headline", "")).strip(),
                themes=themes,
                weekend_project=weekend_project,
            )
        except Exception as exc:  # noqa: BLE001 - never block email on optional weekly brief
            warnings.append(f"本周灵感复盘模块加载失败，已跳过：{exc}")
            return None

    def _load_single_digest(self, channel: ChannelSpec, path: Path) -> _ChannelDigest:
        if not path.exists():
            raise FileNotFoundError(f"未找到 Digest 文件：{path}")

        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"Digest 顶层必须是 JSON 对象（{path}）")

        missing = [key for key in REQUIRED_DIGEST_KEYS if key not in raw]
        if missing:
            raise ValueError(f"Digest 缺少字段：{', '.join(missing)}（{path}）")

        raw_categories = raw["categories"]
        if not isinstance(raw_categories, list):
            raise ValueError(f"Digest 中的 categories 必须是数组（{path}）")

        categories: list[_DigestCategory] = []
        for index, raw_cat in enumerate(raw_categories):
            if not isinstance(raw_cat, dict):
                raise ValueError(f"categories[{index}] 必须是对象（{path}）")
            for key in ("name", "color", "items"):
                if key not in raw_cat:
                    raise ValueError(f"categories[{index}] 缺少字段 {key}（{path}）")
            if not isinstance(raw_cat["items"], list):
                raise ValueError(f"categories[{index}].items 必须是数组（{path}）")

            items = tuple(
                _DigestItem(
                    title=str(item.get("title", "")).strip(),
                    source=str(item.get("source", "")).strip(),
                    summary=str(item.get("summary", "")).strip(),
                    url=str(item.get("url", "")).strip(),
                )
                for item in raw_cat["items"]
                if isinstance(item, dict)
            )
            if items:
                categories.append(
                    _DigestCategory(
                        name=str(raw_cat["name"]).strip(),
                        color=str(raw_cat["color"]).strip() or "#2563EB",
                        items=items,
                    )
                )

        if not categories:
            raise ValueError(f"Digest 不包含有效资讯条目（{path}）")

        return _ChannelDigest(
            channel_id=channel.id,
            display_name=channel.display_name,
            date=str(raw["date"]).strip(),
            weekday=str(raw["weekday"]).strip(),
            headline=str(raw["headline"]).strip(),
            categories=tuple(categories),
        )

    def _build_subject(
        self, sections: Sequence[_ChannelDigest], has_weekly_brief: bool = False
    ) -> str:
        primary = sections[0]
        headline = primary.headline
        if len(headline) > MAX_SUBJECT_HEADLINE_CHARS:
            headline = headline[:MAX_SUBJECT_HEADLINE_CHARS] + "…"

        if len(sections) == 1:
            prefix = primary.display_name
        else:
            joined = " + ".join(section.display_name for section in sections)
            prefix = f"每日情报合刊（{joined}）"

        special_tag = " · 周报特刊" if has_weekly_brief else ""
        return f"{prefix}{special_tag} · {primary.date} {primary.weekday}｜{headline}"

    def _render_html(
        self,
        sections: Sequence[_ChannelDigest],
        sparks: Sequence[_SparkSummary],
        weekly_brief: _WeeklyBriefSummary | None,
        dashboard_url: str,
    ) -> str:
        env = Environment(
            loader=FileSystemLoader(str(self._template_dir)),
            autoescape=select_autoescape(["html", "xml"]),
        )
        template = env.get_template(self._template_name)
        primary = sections[0]
        insp_url = (
            f"{dashboard_url}&channel=inspirations"
            if "?" in dashboard_url
            else f"{dashboard_url}?channel=inspirations"
        )
        return template.render(
            date=primary.date,
            weekday=primary.weekday,
            headline=primary.headline,
            sections=sections,
            sparks=sparks,
            weekly_brief=weekly_brief,
            is_multi_channel=len(sections) > 1,
            dashboard_url=dashboard_url,
            inspirations_url=insp_url,
        )
