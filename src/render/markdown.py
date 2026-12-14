"""Markdown 简报渲染:今日必读 + 分类分节,每条以中文新闻句链接原文。

渲染顺序:日期标题 → 统计 → 今日必读 → 按配置顺序的分类分节。
站点生成器(src/publish/build_site.py)按同一格式解析,新增字段需两边同步。
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping
from datetime import datetime
from urllib.parse import quote, urlsplit

from src.models import ContentItem

# 简报各部分中文标签
_LABELS = {
    "title": "每日简报",
    "stats": "本期精选",
    "items": "条",
    "no_items": "今天没有精选内容。",
    "must_read": "今日必读",
    "must_read_id": "must-read",
    "category": "分类",
    "source": "来源",
    "published": "发布于",
}


def _plain_markdown_text(text: str) -> str:
    """把外部标题与模型摘要作为纯文本写入 Markdown，不接受 HTML 或嵌套链接。"""
    text = " ".join(text.split())
    return (
        text.replace("\\", "\\\\")
        .replace("[", r"\[")
        .replace("]", r"\]")
        .replace("(", r"\(")
        .replace(")", r"\)")
        .replace("*", r"\*")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _escape_link_url(url: str) -> str:
    """只接受绝对 HTTP(S) 链接，并编码 Markdown URL 分隔符。"""
    url = url.strip()
    try:
        parsed = urlsplit(url)
    except ValueError:
        return "#"
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return "#"
    return quote(url, safe=":/?#[]@!$&'*,;=%+~")


def _parent_category(item: ContentItem) -> str:
    """条目所属顶层分类(ai-research/ai-papers → ai-research)。"""
    path = (
        item.processing.analysis.category_path
        if item.processing and item.processing.analysis
        else (item.category or "unknown")
    )
    return path.split("/", 1)[0] if "/" in path else path


def _category_name(cat: str, category_labels: Mapping[str, str] | None) -> str:
    """顶层分类的中文显示名,未配置时用分类 ID(未知分类显示「其他」)。"""
    return (category_labels or {}).get(cat, "其他" if cat == "unknown" else cat)


def _ordered_categories(grouped: dict[str, list[ContentItem]], category_labels: Mapping[str, str] | None) -> list[str]:
    """分节顺序:先按配置顺序,配置里没有的分类按字母序排在后面。"""
    configured = [cat for cat in (category_labels or {}) if cat in grouped]
    rest = sorted(cat for cat in grouped if cat not in configured)
    return configured + rest


def render_markdown(
    items: list[ContentItem],
    date: datetime,
    period: str | None = None,
    category_labels: Mapping[str, str] | None = None,
    must_read: list[ContentItem] | None = None,
) -> str:
    """渲染中文日报:今日必读在前,其余按分类分节,新闻句作为链接标题。

    period 非空时标题用它(区间合刊,如 "2026-10-24 ~ 2026-11-02"),否则用单日日期。
    category_labels 的键顺序即分节顺序(配置顺序)。
    must_read 条目单独成节并标注所属分类,不再重复出现在分类节里。

    示例:
        md = render_markdown(items, date=datetime.now(), category_labels=labels, must_read=top3)
    """
    date_str = period or date.strftime("%Y-%m-%d")

    lines: list[str] = []
    lines.append(f"# {_LABELS['title']} · {date_str}")
    lines.append("")

    if not items:
        lines.append(_LABELS["no_items"])
        return "\n".join(lines)

    # 显示精选总数,不暴露内部排序分数。
    lines.append(f"**{_LABELS['stats']}**：{len(items)} {_LABELS['items']}")
    lines.append("")

    must_read = must_read or []
    must_ids = {item.id for item in must_read}

    if must_read:
        lines.append(f"## {_LABELS['must_read']} {{#{_LABELS['must_read_id']}}}")
        lines.append("")
        for item in must_read:
            _render_item(lines, item, category=_category_name(_parent_category(item), category_labels))
            lines.append("")

    grouped: dict[str, list[ContentItem]] = defaultdict(list)
    for item in items:
        if item.id not in must_ids:
            grouped[_parent_category(item)].append(item)

    for cat in _ordered_categories(grouped, category_labels):
        category_name = _category_name(cat, category_labels)
        category_id = f" {{#{cat}}}" if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", cat) else ""
        lines.append(f"## {_plain_markdown_text(category_name)}{category_id}")
        lines.append("")

        for item in grouped[cat]:
            _render_item(lines, item)
            lines.append("")

    return "\n".join(lines)


def _render_item(lines: list[str], item: ContentItem, category: str | None = None) -> None:
    """渲染单条新闻:中文新闻句链接到原文,附注行给出分类(仅必读)、来源与发布日期。"""
    analysis = item.processing.analysis if item.processing and item.processing.analysis else None

    headline = (analysis.summary if analysis else "").strip() or item.title or "未命名条目"
    url = item.url or "#"
    lines.append(f"### [{_plain_markdown_text(headline)}]({_escape_link_url(url)})")
    lines.append("")

    meta = []
    if category:
        meta.append(f"{_LABELS['category']} {_plain_markdown_text(category)}")
    meta.append(f"{_LABELS['source']} {_plain_markdown_text(item.source_label)}")
    meta.append(f"{_LABELS['published']} {item.published_at.month}月{item.published_at.day}日")
    lines.append(f"*{' · '.join(meta)}*")
