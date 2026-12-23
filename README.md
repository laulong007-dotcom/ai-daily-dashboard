# ai-daily-dashboard

AI 早报资讯看板：GitHub Actions 定时抓取 RSS → Gemini 分类摘要 → GitHub Pages 静态看板 + Resend 推送 HTML 邮件。

## 目录结构

```
ai-daily-dashboard/
├── .github/
│   └── workflows/
│       └── daily-digest.yml      # 定时任务：抓资讯 -> 调 AI -> 构建看板 -> 发邮件
├── src/
│   ├── fetch_and_summarize.py    # 抓取 RSS + 调用 Gemini API 分类/摘要
│   ├── render_email.py           # 填充数据生成 HTML 邮件并发送（Resend）
│   └── templates/
│       └── email_template.html   # 极简卡片风 HTML 邮件模板
├── public/
│   ├── index.html                # GitHub Pages 静态看板（Tailwind CSS 单页）
│   └── data/
│       └── latest.json           # 每天自动更新的早报 JSON 数据
├── requirements.txt
└── README.md
```

## 数据契约（public/data/latest.json）

```json
{
  "date": "2026-12-23",
  "weekday": "周三",
  "headline": "一句话概括今日核心趋势",
  "categories": [
    {
      "name": "模型发布",
      "color": "#2563EB",
      "items": [
        { "title": "...", "source": "...", "summary": "...", "url": "..." }
      ]
    }
  ]
}
```

## 本地运行

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 生成 latest.json（需要 GEMINI_API_KEY）
export GEMINI_API_KEY="你的 Gemini Key"
python src/fetch_and_summarize.py

# 发送邮件（需要 Resend Key；在仓库根目录执行）
export RESEND_API_KEY="re_xxx"
export TO_EMAIL="you@example.com"
export DASHBOARD_URL="https://laulong007-dotcom.github.io/ai-daily-dashboard/"
export FROM_EMAIL="AI Daily Digest <digest@your-domain.com>"   # 可选
python src/render_email.py
```

`FROM_EMAIL` 未设置时使用 Resend 的测试发件人 `AI Daily Digest <onboarding@resend.dev>`；
正式使用请先在 Resend 验证域名，再换成该域名下的地址，否则只能发送给账号自己的邮箱。

## 部署步骤

1. 在 GitHub 新建仓库 `ai-daily-dashboard`，把本目录推上去。
2. **Settings → Pages**：Source 选择 **GitHub Actions**。
3. **Settings → Secrets and variables → Actions** 添加 3 个密钥：
   - `GEMINI_API_KEY`
   - `RESEND_API_KEY`
   - `TO_EMAIL`
4. 在 **Actions → Daily AI Digest & Deploy → Run workflow** 手动触发一次，验证抓取、部署与邮件推送。
5. 如需扩展数据源，编辑 `src/fetch_and_summarize.py` 中的 `RSS_FEEDS` 数组；
   如需调整分类，同时修改 `CATEGORIES` 与 `render_email.py` 用到的 `public/data/latest.json` 结构说明。
