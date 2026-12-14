"""源工厂:按 URL 形态选择 RSSSource / XSource;RSSHub 路由在无 base_url 时跳过。"""

from __future__ import annotations

import httpx

from src.models import RSSSourceConfig
from src.sources.rss import RSSSource
from src.sources.x import XSource, x_handle


def build_source(
    config: RSSSourceConfig,
    rsshub_base_url: str | None,
    http_client: httpx.AsyncClient,
) -> RSSSource | XSource | None:
    """根据 URL 形态决定源类型:X feed 走 XSource,/ 开头走 RSSHub,http 开头走直链。

    RSSHub 路由但无 base_url 时返回 None(表示该源被跳过)。
    """
    if x_handle(config.url):
        return XSource(config, http_client)
    if config.url.startswith("/") and not config.url.startswith("//"):
        if not rsshub_base_url:
            return None
        merged_config = config.model_copy(update={"url": f"{rsshub_base_url.rstrip('/')}{config.url}"})
        return RSSSource(merged_config, http_client)
    return RSSSource(config, http_client)
