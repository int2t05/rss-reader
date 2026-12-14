"""源注册表:管理所有 Source 实例,供编排层并发抓取。"""

from __future__ import annotations

from src.sources.base import Source


class SourceRegistry:
    """扁平源注册表:按注册顺序保存,供 orchestrator 并发抓取。"""

    def __init__(self) -> None:
        self._sources: list[Source] = []

    def register(self, source: Source) -> None:
        """注册单个源。"""
        self._sources.append(source)

    def all(self) -> list[Source]:
        """返回所有已注册源。"""
        return list(self._sources)

    def __len__(self) -> int:
        return len(self._sources)
