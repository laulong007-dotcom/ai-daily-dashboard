import os
import json
import time
import datetime
import feedparser
from pathlib import Path
from google import genai
from google.genai import types

RSS_FEEDS = [
    {"name": "OpenAI Blog", "url": "https://openai.com/news/rss.xml"},
    {"name": "Hugging Face", "url": "https://huggingface.co/blog/feed.xml"},
    {"name": "GitHub Blog", "url": "https://github.blog/feed/"},
    {"name": "Google AI", "url": "https://blog.google/technology/ai/rss/"},
    {"name": "TechCrunch AI", "url": "https://techcrunch.com/category/artificial-intelligence/feed/"},
    {"name": "Latent Space", "url": "https://www.latent.space/feed"},
    {"name": "Matt Wolfe (YT)", "url": "https://www.youtube.com/feeds/videos.xml?channel_id=UChpleBmo18P08aKCIgti38g"},
    {"name": "AI Explained (YT)", "url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCNJ1Ymd5yFuUPtn21xtRbbw"},
    # YouTube 频道原生 RSS（将 CHANNEL_ID 替换为对应频道的 UC 开头 externalId 即可启用）：
    # {"name": "Pixaroma (YT)", "url": "https://www.youtube.com/feeds/videos.xml?channel_id=CHANNEL_ID"},
]

CATEGORIES = [
    {"name": "模型发布", "color": "#2563EB"},
    {"name": "产品应用", "color": "#059669"},
    {"name": "开发工具", "color": "#7C3AED"},
    {"name": "研究安全", "color": "#DC2626"},
    {"name": "行业动态", "color": "#D97706"},
]

# Gemini 早晚高峰偶发 503 / 限流，重试几次可以避免当天早报漏发
RETRY_ATTEMPTS = 3        # 首次失败后最多重试 3 次（合计最多 4 次调用）
RETRY_WAIT_SECONDS = 10   # 每次重试前等待 10 秒
TRANSIENT_STATUS_CODES = {408, 429, 500, 502, 503, 504}


def fetch_raw_articles(limit_per_feed=5):
    articles = []
    for feed in RSS_FEEDS:
        parsed = feedparser.parse(feed["url"])
        for entry in parsed.entries[:limit_per_feed]:
            articles.append({
                "source": feed["name"],
                "title": entry.get("title", ""),
                "summary": entry.get("summary", "")[:300],
                "url": entry.get("link", ""),
            })
    return articles

def is_transient_error(exc):
    """判断异常是否属于值得重试的临时性错误（503 拥堵、限流、网络抖动等）。"""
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
你是一位专业的 AI 早报主编。请从以下抓取的原始资讯中挑选最有价值的 10-15 条，
翻译并精炼为适合卡片式早报阅读的中文 JSON。

要求：
1. 严格归入以下 5 个分类之一：模型发布、产品应用、开发工具、研究安全、行业动态。
2. 每条 title 简明扼要（20字以内），summary 为 1-2 句核心要点（60字以内）。
3. 保留原始 source 和 url。
4. 仅输出合法 JSON，结构如下：
{{
  "date": "{today.isoformat()}",
  "weekday": "{weekdays[today.weekday()]}",
  "headline": "一句话概括今日核心趋势",
  "categories": [
    {{
      "name": "模型发布",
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

    out_path = Path("public/data/latest.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(digest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成今日早报数据：{out_path}")