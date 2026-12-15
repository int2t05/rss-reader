"""源工厂:按 URL 形态选择 RSSSource 或 XSource。"""

from __future__ import annotations

import httpx

from src.models import RSSSourceConfig
from src.sources.rss import RSSSource
from src.sources.x import HostCircuitBreaker, XSource, x_handle


def build_source(
    config: RSSSourceConfig,
    http_client: httpx.AsyncClient,
    *,
    x_breaker: HostCircuitBreaker | None = None,
) -> RSSSource | XSource:
    """根据 URL 形态决定源类型:X feed 地址走 XSource,其余走 RSSSource 直链。"""
    if x_handle(config.url):
        return XSource(config, http_client, breaker=x_breaker)
    return RSSSource(config, http_client)
