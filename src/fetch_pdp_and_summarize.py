import os
import json
import time
import datetime
import feedparser
from pathlib import Path
from google import genai
from google.genai import types

PDP_RSS_FEEDS = [
    {"name": "Baymard Institute", "url": "https://baymard.com/blog/feed.xml"},
    {"name": "Shopify Blog", "url": "https://www.shopify.com/blog.atom"},
]

PDP_CATEGORIES = [
    {"name": "平台规则", "color": "#DC2626"},
    {"name": "视觉趋势", "color": "#2563EB"},
    {"name": "交互案例", "color": "#059669"},
    {"name": "AIGC提效", "color": "#7C3AED"},
]

RETRY_ATTEMPTS = 3
RETRY_WAIT_SECONDS = 10
TRANSIENT_STATUS_CODES = {408, 429, 500, 502, 503, 504}


def fetch_raw_articles(limit_per_feed=8):
    articles = []
    for feed in PDP_RSS_FEEDS:
        parsed = feedparser.parse(feed["url"])
        for entry in parsed.entries[:limit_per_feed]:
            articles.append({
                "source": feed["name"],
                "title": entry.get("title", ""),
                "summary": entry.get("summary", "")[:350],
                "url": entry.get("link", ""),
            })
    return articles


def is_transient_error(exc):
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
    keywords = (
        "503", "unavailable", "overloaded", "rate limit", "429",
        "timeout", "timed out", "deadline exceeded", "connection reset",
        "temporarily unavailable", "internal server error", "500", "502", "504",
    )
    return any(keyword in message for keyword in keywords)


def summarize_with_gemini(articles):
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    today = datetime.date.today()
    weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

    prompt = f"""
你是一位资深的电商视觉与商品详情页（PDP）情报主编。请从以下抓取的原始资讯中挑选最有价值的 8-12 条
（优先保留与商品详情页、主图转化、电商 UX 交互、视觉趋势、AIGC 商拍提效相关的内容），
翻译并精炼为适合卡片式看板阅读的中文 JSON。

要求：
1. 严格归入以下 4 个分类之一：平台规则、视觉趋势、交互案例、AIGC提效。
2. 每条 title 简明扼要（22字以内），summary 为 1-2 句核心要点（65字以内）。
3. 保留原始 source 和 url。
4. 仅输出合法 JSON，结构如下：
{{
  "date": "{today.isoformat()}",
  "weekday": "{weekdays[today.weekday()]}",
  "headline": "一句话概括本期电商详情页与转化体验核心趋势",
  "categories": [
    {{
      "name": "视觉趋势",
      "color": "#2563EB",
      "items": [
        {{"title": "...", "source": "...", "summary": "...", "url": "..."}}
      ]
    }}
  ]
}}

原始资讯列表：
{json.dumps(articles, ensure_ascii=False)}
"""
    for attempt in range(1, RETRY_ATTEMPTS + 2):
        try:
            response = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.2,
                ),
            )
            return json.loads(response.text)
        except Exception as exc:
            if attempt > RETRY_ATTEMPTS or not is_transient_error(exc):
                raise
            print(f"⚠️ 第 {attempt} 次调用 Gemini 失败：{exc}")
            print(f"   {RETRY_WAIT_SECONDS} 秒后重试，最多重试 {RETRY_ATTEMPTS} 次")
            time.sleep(RETRY_WAIT_SECONDS)


if __name__ == "__main__":
    raw = fetch_raw_articles()
    digest = summarize_with_gemini(raw)

    out_path = Path("public/data/pdp_latest.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(digest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成电商详情页情报数据：{out_path}")
