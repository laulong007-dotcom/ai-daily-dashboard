# **ai-daily-dashboard 接力开发完整代码文档**

本文档汇集了 AI 早报资讯看板（GitHub Actions \+ GitHub Pages 静态看板 \+ HTML 邮件推送）的全部核心结构与代码，方便在 GitHub、本地或 Antigravity 中直接接力开发。

# **一、推荐目录结构**

```
ai-daily-dashboard/
├── .github/
│   └── workflows/
│       └── daily-digest.yml      # 定时任务：抓资讯 -> 调 AI -> 构建看板 -> 发邮件
├── src/
│   ├── fetch_and_summarize.py    # 抓取 RSS + 调用 Gemini API 分类/摘要
│   ├── render_email.py           # 填充数据生成 HTML 邮件并发送（Resend/SMTP）
│   └── templates/
│       └── email_template.html   # 极简卡片风 HTML 邮件模板
├── public/
│   ├── index.html                # GitHub Pages 静态看板（Tailwind CSS 单页）
│   └── data/
│       └── latest.json           # 每天自动更新的早报 JSON 数据
├── requirements.txt
└── README.md
```

# **二、GitHub Actions 工作流（.github/workflows/daily-digest.yml）**

l  
name: Daily AI Digest & Deploy

on:  
schedule:  
\# 每天北京时间 08:00（UTC 00:00）自动执行  
\- cron: '0 0 \* \* \*'  
workflow\_dispatch: \# 支持在 GitHub 网页手动一键触发测试

permissions:  
contents: write  
pages: write  
id-token: write

jobs:  
build-and-notify:  
runs-on: ubuntu-latest  
steps:  
\- name: Checkout repository  
uses: actions/checkout@v4

```
  - name: Setup Python
    uses: actions/setup-python@v5
    with:
      python-version: '3.11'

  - name: Install dependencies
    run: pip install -r requirements.txt

  - name: Fetch news & summarize with AI
    env:
      GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
    run: python src/fetch_and_summarize.py

  - name: Commit updated latest.json
    run: |
      git config user.name "github-actions[bot]"
      git config user.email "github-actions[bot]@users.noreply.github.com"
      git add public/data/latest.json

      git diff --quiet && git diff --staged --quiet || (git commit -m "chore: update daily digest $(date +'%Y-%m-%d')" && git push)
```

\|---\|  
\- name: Send HTML Email Digest  
env:  
RESEND\_API\_KEY: \${{ secrets.RESEND\_API\_KEY }}  
TO\_EMAIL: \${{ secrets.TO\_EMAIL }}  
DASHBOARD\_URL: "https\://\<你的用户名\>.github.io/ai-daily-dashboard/"  
run: python src/render\_email.py

```
  - name: Upload GitHub Pages artifact
    uses: actions/upload-pages-artifact@v3
    with:
      path: ./public

  - name: Deploy to GitHub Pages
    id: deployment
    uses: actions/deploy-pages@v4
```

````

## 三、依赖清单（requirements.txt）

```text
feedparser>=6.0.10
google-genai>=0.3.0
jinja2>=3.1.2
requests>=2.31.0
````

# **四、资讯抓取与 AI 分类脚本（src/fetch\_and\_summarize.py）**

```py
import os
import json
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
]

CATEGORIES = [
    {"name": "模型发布", "color": "#2563EB"},
    {"name": "产品应用", "color": "#059669"},
    {"name": "开发工具", "color": "#7C3AED"},
    {"name": "研究安全", "color": "#DC2626"},
    {"name": "行业动态", "color": "#D97706"},
]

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
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.2,
        ),
    )
    return json.loads(response.text)

if __name__ == "__main__":
    raw = fetch_raw_articles()
    digest = summarize_with_gemini(raw)

    out_path = Path("public/data/latest.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(digest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成今日早报数据：{out_path}")
```

# **五、数据契约示例（public/data/latest.json）**

```
{
  "date": "2026-12-23",
  "weekday": "周三",
  "headline": "今日精选 12 条 AI 动态：多模态推理与本地工作流工具集中更新",
  "categories": [
    {
      "name": "模型发布",
      "color": "#2563EB",
      "items": [
        {
          "title": "开源视觉理解模型迎来新版本，长图与表格解析精度提升",
          "source": "Hugging Face",
          "summary": "新版本在保持显存占用不变的前提下，显著增强了文档排版还原与多语言 OCR 能力。",
          "url": "https://example.com/news-1"
        }
      ]
    },
    {
      "name": "开发工具",
      "color": "#7C3AED",
      "items": [
        {
          "title": "主流 AI 编程插件新增自动工作流与多仓库上下文同步",
          "source": "GitHub Blog",
          "summary": "支持跨项目引用设计规范与 API 文档，减少重复提示词配置。",
          "url": "https://example.com/news-2"
        }
      ]
    }
  ]
}
```

# **六、极简卡片风 HTML 邮件模板（src/templates/email\_template.html）**

```
<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>AI 资讯早报 - {{ date }}</title>
</head>
<body style="margin:0; padding:0; background-color:#F4F5F7; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'PingFang SC','Microsoft YaHei',sans-serif; color:#111827;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background-color:#F4F5F7; padding:24px 12px;">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="max-width:600px; width:100%; background-color:#FFFFFF; border-radius:16px; overflow:hidden; border:1px solid #E5E7EB;">
          <tr>
            <td style="padding:28px 28px 20px 28px; border-bottom:1px solid #F3F4F6;">
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0">
                <tr>
                  <td>
                    <span style="display:inline-block; font-size:12px; font-weight:600; color:#4F46E5; background-color:#EEF2FF; padding:4px 10px; border-radius:999px; letter-spacing:0.3px;">
                      DAILY BRIEF · {{ date }} {{ weekday }}
                    </span>
                  </td>
                  <td align="right" style="font-size:12px; color:#6B7280;">AI 早报看板</td>
                </tr>
              </table>
              <h1 style="margin:14px 0 8px 0; font-size:22px; line-height:1.35; font-weight:700; color:#111827;">今日 AI 核心动态</h1>
              <p style="margin:0; font-size:14px; line-height:1.6; color:#4B5563;">{{ headline }}</p>
            </td>
          </tr>
          <tr>
            <td style="padding:20px 28px 8px 28px;">
              {% for cat in categories %}
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="margin-top:8px; margin-bottom:12px;">
                <tr>
                  <td>
                    <span style="display:inline-block; width:8px; height:8px; border-radius:50%; background-color:{{ cat.color }}; margin-right:6px; vertical-align:middle;"></span>
                    <span style="font-size:13px; font-weight:700; color:#374151; letter-spacing:0.5px; vertical-align:middle;">{{ cat.name }}</span>
                  </td>
                </tr>
              </table>
              {% for item in cat.items %}
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background-color:#F9FAFB; border:1px solid #ECEEF2; border-radius:12px; margin-bottom:12px;">
                <tr>
                  <td style="padding:16px 18px;">
                    <div style="font-size:11px; font-weight:600; color:#6B7280; margin-bottom:6px; text-transform:uppercase; letter-spacing:0.4px;">{{ item.source }}</div>
                    <a href="{{ item.url }}" target="_blank" style="display:block; font-size:15px; line-height:1.45; font-weight:600; color:#111827; text-decoration:none; margin-bottom:6px;">{{ item.title }}</a>
                    <p style="margin:0; font-size:13px; line-height:1.55; color:#4B5563;">{{ item.summary }}</p>
                  </td>
                </tr>
              </table>
              {% endfor %}
              {% endfor %}
            </td>
          </tr>
          <tr>
            <td align="center" style="padding:16px 28px 28px 28px;">
              <a href="{{ dashboard_url }}" target="_blank" style="display:inline-block; background-color:#111827; color:#FFFFFF; font-size:14px; font-weight:600; text-decoration:none; padding:12px 26px; border-radius:10px;">查看完整交互版看板 →</a>
              <p style="margin:16px 0 0 0; font-size:12px; color:#9CA3AF; line-height:1.5;">由 GitHub Actions 自动整理并推送 · 如需调整分类或数据源，请修改仓库配置。</p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>
```

# **七、Atoll 风格静态交互看板（public/index.html）**

```
<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>AI 早报资讯看板</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "PingFang SC", "Microsoft YaHei", sans-serif; }
  </style>
</head>
<body class="bg-[#F4F5F7] text-gray-900 min-h-screen antialiased">
  <div class="max-w-5xl mx-auto px-4 sm:px-6 py-8 sm:py-12">
    <header class="mb-8">
      <div class="flex flex-wrap items-center justify-between gap-4 mb-3">
        <span id="badge-date" class="inline-flex items-center px-3 py-1 rounded-full text-xs font-semibold bg-indigo-50 text-indigo-600 border border-indigo-100">DAILY BRIEF</span>
        <span class="text-xs text-gray-400">自动更新 · GitHub Pages</span>
      </div>
      <h1 class="text-3xl sm:text-4xl font-bold tracking-tight text-gray-900 mb-2">AI 早报看板</h1>
      <p id="headline" class="text-base text-gray-500 max-w-2xl">正在加载今日最新动态...</p>
    </header>
    <nav id="tabs" class="flex flex-wrap items-center gap-2 mb-8">
      <button data-cat="ALL" class="tab-btn px-4 py-1.5 rounded-full text-sm font-medium bg-gray-900 text-white transition">全部</button>
    </nav>
    <main id="cards-grid" class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4"></main>
    <footer class="mt-14 pt-6 border-t border-gray-200 text-center text-xs text-gray-400">
      Powered by GitHub Actions &amp; Gemini · 点击卡片标题可直达原文
    </footer>
  </div>
  <script>
    let globalData = null;
    let currentCat = "ALL";
    async function loadDigest() {
      try {
        const res = await fetch("./data/latest.json?t=" + Date.now());
        globalData = await res.json();
        document.getElementById("badge-date").textContent = `DAILY BRIEF · ${globalData.date} ${globalData.weekday}`;
        document.getElementById("headline").textContent = globalData.headline;
        renderTabs();
        renderCards();
      } catch (err) {
        document.getElementById("headline").textContent = "暂未找到今日数据，请先运行 GitHub Actions 生成 latest.json。";
      }
    }
    function renderTabs() {
      const tabs = document.getElementById("tabs");
      const extra = globalData.categories.map(cat => `
        <button data-cat="${cat.name}" class="tab-btn px-4 py-1.5 rounded-full text-sm font-medium bg-white text-gray-600 border border-gray-200 hover:bg-gray-100 transition flex items-center gap-1.5">
          <span class="w-2 h-2 rounded-full" style="background:${cat.color}"></span>
          ${cat.name}
        </button>
      `).join("");
      tabs.innerHTML += extra;
      document.querySelectorAll(".tab-btn").forEach(btn => {
        btn.addEventListener("click", () => {
          currentCat = btn.dataset.cat;
          document.querySelectorAll(".tab-btn").forEach(b => {
            b.classList.remove("bg-gray-900", "text-white", "border-transparent");
            b.classList.add("bg-white", "text-gray-600", "border-gray-200");
          });
          btn.classList.remove("bg-white", "text-gray-600", "border-gray-200");
          btn.classList.add("bg-gray-900", "text-white", "border-transparent");
          renderCards();
        });
      });
    }
    function renderCards() {
      const grid = document.getElementById("cards-grid");
      const items = [];
      globalData.categories.forEach(cat => {
        if (currentCat === "ALL" || currentCat === cat.name) {
          cat.items.forEach(item => items.push({ ...item, catName: cat.name, catColor: cat.color }));
        }
      });
      grid.innerHTML = items.map(item => `
        <article class="bg-white rounded-2xl p-5 border border-gray-200/80 shadow-sm hover:shadow-md transition flex flex-col justify-between">
          <div>
            <div class="flex items-center justify-between gap-2 mb-3">
              <span class="inline-flex items-center gap-1.5 text-xs font-semibold text-gray-600">
                <span class="w-2 h-2 rounded-full" style="background:${item.catColor}"></span>
                ${item.catName}
              </span>
              <span class="text-[11px] font-medium text-gray-400 uppercase tracking-wide">${item.source}</span>
            </div>
            <a href="${item.url}" target="_blank" rel="noopener" class="block text-base font-semibold text-gray-900 hover:text-indigo-600 leading-snug mb-2 transition">${item.title}</a>
            <p class="text-sm text-gray-500 leading-relaxed">${item.summary}</p>
          </div>
          <div class="mt-4 pt-3 border-t border-gray-100 flex justify-end">
            <a href="${item.url}" target="_blank" rel="noopener" class="text-xs font-medium text-indigo-600 hover:text-indigo-800">阅读原文 →</a>
          </div>
        </article>
      `).join("");
    }
    loadDigest();
  </script>
</body>
</html>
```

# **八、GitHub 接力部署步骤**

* 在 GitHub 新建私有或公开仓库 `ai-daily-dashboard`，并在 **Settings → Pages** 中将 Source 设为 **GitHub Actions**。  
* 在 **Settings → Secrets and variables → Actions** 中添加 3 个密钥：`GEMINI_API_KEY`、`RESEND_API_KEY`、`TO_EMAIL`。  
* 如需扩展数据源（例如加入电商、PDP 设计或 AIGC 行业动态），直接编辑 `src/fetch_and_summarize.py` 中的 `RSS_FEEDS` 数组。  
* 在 Actions 中手动触发一次 `Daily AI Digest & Deploy` 验证数据抓取、静态页面部署与邮件推送。

