"""CategoryRegistry:从主配置的 categories 段加载分类树,按名/路径查询。

分类树只在 data/config.json 维护一份;注册表保留配置顺序,即简报分节顺序。
"""

from __future__ import annotations

import json
from typing import Any

from src.models import CategoryConfig


class CategoryRegistry:
    """分类树注册表:只保留 enabled 分类,顺序即配置顺序。

    示例:
        registry = CategoryRegistry(config.categories)
        registry.get_by_path("ai-research/ai-vendor").threshold  # → 7.0
    """

    def __init__(self, raw_categories: dict[str, dict[str, Any]]):
        """从 config.json 的 categories 段加载,跳过 enabled=False 的分类。"""
        self._categories: dict[str, CategoryConfig] = {}
        for name, raw in raw_categories.items():
            if not raw.get("enabled", False):
                continue
            self._categories[name] = CategoryConfig(
                name=name,
                enabled=True,
                display_name=raw.get("display_name", name),
                threshold=float(raw.get("threshold", 5.0)),
                digest_limit=int(raw.get("digest_limit", 5)),
                children=list(raw.get("children", [])),
            )

    def all(self) -> list[CategoryConfig]:
        """返回所有已加载(enabled)分类,按配置顺序。"""
        return list(self._categories.values())

    def get(self, name: str) -> CategoryConfig | None:
        """按分类名精确查询。"""
        return self._categories.get(name)

    def get_by_path(self, category_path: str) -> CategoryConfig | None:
        """按分类路径查询:精确匹配或前缀匹配(路径首段为分类名)。

        示例:"ai-research/ai-vendor" → 匹配 "ai-research"
        """
        if not category_path:
            return None
        if category_path in self._categories:
            return self._categories[category_path]
        prefix = category_path.split("/", 1)[0]
        return self._categories.get(prefix)

    def category_tree_json(self) -> str:
        """生成分类树 JSON 字符串,供 Tier1 prompt 注入。"""
        tree = {
            name: {
                "display_name": cat.display_name,
                "threshold": cat.threshold,
                "children": cat.children,
            }
            for name, cat in self._categories.items()
        }
        return json.dumps(tree, ensure_ascii=False, indent=2)
