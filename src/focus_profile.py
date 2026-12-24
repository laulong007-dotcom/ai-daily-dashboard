"""FocusProfile loader for zero-extra-cost targeted inspiration and weekly synthesis."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

FOCUS_FILENAME = "focus.json"
MAX_FOCUS_ITEMS = 8
MAX_ITEM_CHARS = 120


@dataclass(frozen=True)
class FocusProfile:
    projects: tuple[str, ...] = ()
    blockers: tuple[str, ...] = ()
    updated_at: str = ""

    @property
    def is_empty(self) -> bool:
        return not self.projects and not self.blockers

    def to_prompt_block(self, target: str = "daily") -> str:
        if self.is_empty:
            return ""
        lines: list[str] = []
        if self.projects:
            lines.append("- 近期推进项目：" + "；".join(self.projects))
        if self.blockers:
            lines.append("- 当前卡点/待破局问题：" + "；".join(self.blockers))

        if target == "weekly":
            header = (
                "读者近期聚焦上下文（请优先让「周末 2 小时微实验」和至少 1 条跨界暗线"
                "精准回应以下项目或卡点，其余保持客观洞察，不要生硬套用）："
            )
        else:
            header = (
                "读者近期聚焦上下文（请优先让「🛠 拿来即用」和「⚡ 跨界碰撞」透镜"
                "精准回应以下项目或卡点，其余透镜保持开放发散，不要生硬套用）："
            )
        return "\n" + header + "\n" + "\n".join(lines) + "\n"


def _clean_string_list(raw: object) -> tuple[str, ...]:
    if not isinstance(raw, list):
        return ()
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        text = item.strip()[:MAX_ITEM_CHARS]
        if text and text not in seen:
            seen.add(text)
            cleaned.append(text)
        if len(cleaned) >= MAX_FOCUS_ITEMS:
            break
    return tuple(cleaned)


def load_focus_profile(
    data_dir: Path, warnings: list[str] | None = None
) -> FocusProfile:
    """Load `focus.json` from `data_dir`, degrading gracefully to empty on missing/corrupt files."""
    path = Path(data_dir) / FOCUS_FILENAME
    if not path.exists():
        return FocusProfile()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            if warnings is not None:
                warnings.append(f"聚焦配置格式异常（{path.name}），已忽略。")
            return FocusProfile()
        return FocusProfile(
            projects=_clean_string_list(raw.get("projects")),
            blockers=_clean_string_list(raw.get("blockers")),
            updated_at=str(raw.get("updatedAt", "")).strip(),
        )
    except Exception as exc:  # noqa: BLE001 - never block synthesis on malformed focus config
        if warnings is not None:
            warnings.append(f"读取聚焦配置失败（{path.name}），已忽略：{exc}")
        return FocusProfile()
