"""X 账号时间线源:经 FxEmbed 的 RSS 读取,只保留账号本人的帖子。

FxEmbed 的时间线 feed 同时包含本人帖子与转推(链接指向被转推作者),
这里按链接里的账号名过滤,并把链接统一成 x.com 永久链接。

实测(2026-12):FxEmbed 单次请求成功率波动很大(约 15%-50%,失败时返回 500/404 或超时),
count 参数没有明显影响;fxtwitter.com(同一服务的镜像)与 teapawt.org 作为备用域名。
未取到的条目留在 feed 队列里,下次运行继续消费。
"""

from __future__ import annotations

import asyncio
import logging
import re
from urllib.parse import urlsplit

import httpx

from src.models import ContentItem, RSSSourceConfig
from src.sources.rss import _HEADERS, parse_feed

logger = logging.getLogger(__name__)

# FxEmbed 两个域名指向同一服务,互为镜像;teapawt 为独立备用 RSS
_X_MIRRORS = ("fixupx.com", "fxtwitter.com")
_X_FALLBACK = "https://teapawt.org/{handle}/rss"
_X_ROUNDS = 2  # 全部域名失败后的重试轮数
_X_RETRY_DELAY = 10.0  # 两轮之间的等待秒数
_X_TIMEOUT = 20.0  # 单次请求超时:成功响应多在 1-15 秒

_POST_URL_RE = re.compile(
    r"^https?://(?:x\.com|twitter\.com|fixupx\.com|fxtwitter\.com)/([^/?#]+)/status/(\d+)",
    re.IGNORECASE,
)


def x_handle(feed_url: str) -> str | None:
    """从 X feed 地址解析账号名;非 X feed 返回 None。

    示例:
        x_handle("https://fixupx.com/OpenAI/feed.xml") → "OpenAI"
    """
    parts = urlsplit(feed_url)
    if parts.hostname not in _X_MIRRORS:
        return None
    segments = parts.path.split("/")
    return segments[1] if len(segments) > 1 and segments[1] else None


def keep_own_posts(items: list[ContentItem], handle: str) -> list[ContentItem]:
    """只保留链接属于该账号的帖子(排除转推),链接统一为 x.com 永久链接。"""
    own: list[ContentItem] = []
    for item in items:
        match = _POST_URL_RE.match(item.url)
        if match is None or match.group(1).casefold() != handle.casefold():
            continue
        item.url = f"https://x.com/{match.group(1)}/status/{match.group(2)}"
        item.metadata["handle"] = match.group(1)
        own.append(item)
    return own


class XSource:
    """X 账号时间线源:按域名顺序尝试,任一成功即返回本人帖子。

    示例:
        cfg = RSSSourceConfig(name="OpenAI", url="https://fixupx.com/OpenAI/feed.xml", category="x/labs")
        source = XSource(cfg, client)
        items = await source.fetch()  # 仅 OpenAI 本人帖子,url 为 x.com 永久链接
    """

    def __init__(self, config: RSSSourceConfig, http_client: httpx.AsyncClient):
        self.config = config
        self.client = http_client
        self.handle = x_handle(config.url) or ""

    @property
    def category(self) -> str:
        """源归入的分类路径(如 "x/labs")。"""
        return self.config.category

    def feed_urls(self) -> list[str]:
        """候选 feed 地址:两个镜像域名在前,独立备用 RSS 在后。"""
        return [f"https://{host}/{self.handle}/feed.xml" for host in _X_MIRRORS] + [
            _X_FALLBACK.format(handle=self.handle)
        ]

    async def fetch(self) -> list[ContentItem]:
        """依次尝试候选地址,返回账号本人的帖子;全部失败返回空列表(不抛异常)。"""
        for round_no in range(_X_ROUNDS):
            if round_no:
                await asyncio.sleep(_X_RETRY_DELAY)
            for url in self.feed_urls():
                items = await self._try(url)
                if items is None:
                    continue
                own = keep_own_posts(items, self.handle)
                if own:
                    return own
                logger.info("X feed %s 没有 @%s 本人帖子", url, self.handle)
        logger.warning("X 源 %s 全部尝试失败(@%s)", self.config.name, self.handle)
        return []

    async def _try(self, url: str) -> list[ContentItem] | None:
        """请求单个候选地址:失败或空 feed 返回 None,供调用方尝试下一个。"""
        try:
            response = await self.client.get(
                url, follow_redirects=True, headers=_HEADERS, timeout=_X_TIMEOUT
            )
            response.raise_for_status()
            items = parse_feed(response.text, self.config)
        except Exception as e:
            logger.info("X feed %s 失败:%s", url, e)
            return None
        return items or None
