"""读取 latest.json -> 用 Jinja2 渲染 HTML 邮件 -> 通过 Resend API 发送。

环境变量：
    RESEND_API_KEY  必填，Resend 控制台生成的 API Key。
    TO_EMAIL        必填，收件人地址；多个收件人用英文逗号分隔。
    DASHBOARD_URL   必填，GitHub Pages 看板地址，渲染成邮件底部按钮的链接。
    FROM_EMAIL      可选，发件人；默认使用 Resend 的测试发件人
                    "AI Daily Digest <onboarding@resend.dev>"，
                    生产环境请改成自己已验证域名下的地址。
"""

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import requests
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"
DATA_FILE = ROOT_DIR / "public" / "data" / "latest.json"

RESEND_ENDPOINT = "https://api.resend.com/emails"
DEFAULT_FROM = "AI Daily Digest <onboarding@resend.dev>"
REQUIRED_KEYS = ("date", "weekday", "headline", "categories")


def require_env(name):
    """读取必填环境变量，缺失时抛出带中文提示的异常。"""
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"缺少必需的环境变量：{name}")
    return value


def load_digest(path=DATA_FILE):
    """读取并校验早报 JSON，返回 dict。"""
    if not path.exists():
        raise FileNotFoundError(
            f"未找到早报数据：{path}，请先运行 src/fetch_and_summarize.py"
        )

    digest = json.loads(path.read_text(encoding="utf-8"))

    missing = [key for key in REQUIRED_KEYS if key not in digest]
    if missing:
        raise ValueError(f"早报数据缺少字段：{', '.join(missing)}（{path}）")

    if not isinstance(digest["categories"], list):
        raise ValueError(f"早报数据中的 categories 必须是数组（{path}）")

    for index, category in enumerate(digest["categories"]):
        if not isinstance(category, dict):
            raise ValueError(f"categories[{index}] 必须是对象（{path}）")
        for key in ("name", "color", "items"):
            if key not in category:
                raise ValueError(f"categories[{index}] 缺少字段 {key}（{path}）")
        if not isinstance(category["items"], list):
            raise ValueError(f"categories[{index}].items 必须是数组（{path}）")

    return digest


def to_namespace(value):
    """把 dict / list 递归转成可以用点语法访问的对象。

    Jinja2 解析 `cat.items` 时会先做属性查找，dict 自带的 items() 方法会
    抢先命中，导致文档里的 `{% for item in cat.items %}` 报错，
    因此渲染前先把 JSON 结构转成 SimpleNamespace。
    """
    if isinstance(value, dict):
        return SimpleNamespace(**{key: to_namespace(val) for key, val in value.items()})
    if isinstance(value, list):
        return [to_namespace(val) for val in value]
    return value


def build_subject(digest):
    """生成邮件标题：AI 早报 · 日期 星期｜headline。"""
    headline = str(digest["headline"]).strip()
    # 邮件客户端标题过长会被截断，这里限制在 60 字以内
    if len(headline) > 60:
        headline = headline[:60] + "…"
    return f"AI 早报 · {digest['date']} {digest['weekday']}｜{headline}"


def render_html(digest, dashboard_url):
    """用 Jinja2 渲染 src/templates/email_template.html。"""
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    template = env.get_template("email_template.html")
    return template.render(
        date=digest["date"],
        weekday=digest["weekday"],
        headline=digest["headline"],
        categories=to_namespace(digest["categories"]),
        dashboard_url=dashboard_url,
    )


def parse_recipients(raw):
    """把逗号分隔的 TO_EMAIL 拆成收件人列表。"""
    recipients = [addr.strip() for addr in raw.replace(";", ",").split(",") if addr.strip()]
    if not recipients:
        raise RuntimeError("TO_EMAIL 中没有有效的收件人地址")
    return recipients


def send_email(api_key, sender, recipients, subject, html):
    """调用 Resend API 发送 HTML 邮件，返回接口响应 JSON。"""
    payload = {
        "from": sender,
        "to": recipients,
        "subject": subject,
        "html": html,
    }
    response = requests.post(
        RESEND_ENDPOINT,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=30,
    )

    if not response.ok:
        raise RuntimeError(
            f"Resend API 返回 {response.status_code}：{response.text[:500]}"
        )

    try:
        return response.json()
    except ValueError:
        return {"raw": response.text}


def main():
    api_key = require_env("RESEND_API_KEY")
    to_email = require_env("TO_EMAIL")
    dashboard_url = require_env("DASHBOARD_URL")
    sender = os.environ.get("FROM_EMAIL", "").strip() or DEFAULT_FROM

    digest = load_digest()
    html = render_html(digest, dashboard_url)
    subject = build_subject(digest)
    recipients = parse_recipients(to_email)

    result = send_email(api_key, sender, recipients, subject, html)

    print(f"✅ 邮件已发送：{', '.join(recipients)}")
    print(f"   标题：{subject}")
    print(f"   Resend 返回：{json.dumps(result, ensure_ascii=False)}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - Actions 日志里需要一行清晰的中文报错
        print(f"❌ 发送邮件失败：{exc}", file=sys.stderr)
        sys.exit(1)
