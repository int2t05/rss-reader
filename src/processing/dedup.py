"""Tier2 去重与分组:跨源 URL 去重(保留高分)+ 按顶层分类分组。

URL 去重依赖 utils/url.normalize_url 规范化(去 fragment/追踪参数/统一 https/小写 host)。
分组按 category_path 的父分类前缀(ai-research/ai-papers → ai-research),主题去重与阅读预算都用它。
"""

from __future__ import annotations

from collections import defaultdict

from src.models import ContentItem
from src.utils.url import normalize_url


def item_score(item: ContentItem) -> float:
    """提取 item 的 Tier1 分数,无 analysis 返回 0.0。"""
    if item.processing and item.processing.analysis:
        return item.processing.analysis.score
    return 0.0


def dedup_by_url(items: list[ContentItem]) -> list[ContentItem]:
    """跨源 URL 去重:规范化 URL 后按 URL 合并,同 URL 保留分数最高的。

    示例:
        items = [item_from_hn, item_from_reddit_same_url]
        result = dedup_by_url(items)  # 保留 score 更高的那条
    """
    by_url: dict[str, ContentItem] = {}
    for item in items:
        norm = normalize_url(item.url)
        existing = by_url.get(norm)
        if existing is None or item_score(item) > item_score(existing):
            by_url[norm] = item
    return list(by_url.values())


def group_by_category(items: list[ContentItem]) -> dict[str, list[ContentItem]]:
    """按顶层分类分组:键是 category_path 的首段(如 "ai-research")。

    无 analysis 或分类路径为空的条目被跳过。
    """
    grouped: dict[str, list[ContentItem]] = defaultdict(list)
    for item in items:
        if not item.processing or not item.processing.analysis:
            continue
        path = item.processing.analysis.category_path
        if path:
            grouped[path.split("/", 1)[0]].append(item)
    return dict(grouped)
