"""X 账号时间线源:FxEmbed RSS/Atom + Twitter Syndication 双通道读取,只保留账号本人帖子。

通道策略(免密钥、无服务器):
1. 主通道:FxEmbed 镜像(fxtwitter.com / fixupx.com 的 RSS 与 Atom)
2. 备用通道:Twitter 官方公开嵌入接口(syndication.twitter.com 的 __NEXT_DATA__ JSON)
3. 工程稳定性:配合编排层低并发(<=2)、温和请求间隔与主机级 429 熔断,避免 38 个账号瞬时打爆上游。
未取到的条目留在队列里,下次运行继续消费。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections import Counter
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx

from src.models import ContentItem, RSSSourceConfig
from src.sources.rss import _HEADERS, _entry_id, html_to_text, parse_feed

logger = logging.getLogger(__name__)

# FxEmbed 两个镜像域名 + Twitter 官方公开嵌入时间线
_X_MIRRORS = ("fxtwitter.com", "fixupx.com")
_X_SYNDICATION_HOST = "syndication.twitter.com"
_X_SYNDICATION_URL = "https://syndication.twitter.com/srv/timeline-profile/screen-name/{handle}"

_X_ROUNDS = 2  # 全部通道失败后的重试轮数
_X_RETRY_DELAY = 3.0  # 两轮之间的退避秒数
_X_REQUEST_DELAY = 0.5  # 单次请求前的温和间隔,降低并发突发触发风控的概率
_X_TIMEOUT = 15.0  # 单次请求超时秒数
_BREAKER_THRESHOLD = 3  # 同一主机连续 429 达到此次数后,本轮自动熔断

# Syndication 页面需要常规浏览器 Accept/UA 头
_SYNDICATION_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

_POST_URL_RE = re.compile(
    r"^https?://(?:x\.com|twitter\.com|fixupx\.com|fxtwitter\.com)/([^/?#]+)/status/(\d+)",
    re.IGNORECASE,
)
_NEXT_DATA_RE = re.compile(
    r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>',
    re.DOTALL | re.IGNORECASE,
)


class HostCircuitBreaker:
    """主机级 429 熔断器(按单次运行隔离):连续触发 429 达阈值后本轮直接跳过该主机。"""

    def __init__(self, threshold: int = _BREAKER_THRESHOLD) -> None:
        self.threshold = threshold
        self._consecutive_429: Counter[str] = Counter()
        self._tripped: set[str] = set()

    def is_open(self, host: str) -> bool:
        """主机是否已熔断。"""
        return host in self._tripped

    def record_success(self, host: str) -> None:
        """成功响应重置该主机连续 429 计数。"""
        self._consecutive_429[host] = 0

    def record_rate_limit(self, host: str) -> None:
        """记录一次 429;达到阈值时熔断该主机。"""
        self._consecutive_429[host] += 1
        if self._consecutive_429[host] >= self.threshold and host not in self._tripped:
            self._tripped.add(host)
            logger.warning("X 上游 %s 连续 %d 次 429,本轮熔断跳过", host, self.threshold)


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


def _parse_x_time(value: str | None) -> datetime | None:
    """解析 Twitter created_at(如 'Mon Dec 14 18:30:00 +0000 2026')或 ISO 时间。"""
    if not value:
        return None
    try:
        dt = datetime.strptime(value, "%a %b %d %H:%M:%S %z %Y")
        return dt.astimezone(UTC)
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(value)
        return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    except ValueError:
        return None


def parse_syndication(html: str, config: RSSSourceConfig) -> list[ContentItem]:
    """从 Twitter Syndication 页面解析 __NEXT_DATA__ 时间线为 ContentItem 列表(纯函数)。

    跳过转推与缺少必要字段的条目;生成与 FxEmbed 相同的规范 URL 与去重 ID,
    确保双通道切换时不会对同一条推文重复入队。
    """
    match = _NEXT_DATA_RE.search(html or "")
    if not match:
        return []
    try:
        payload = json.loads(match.group(1))
    except json.JSONDecodeError:
        return []

    entries = (
        payload.get("props", {})
        .get("pageProps", {})
        .get("timeline", {})
        .get("entries", [])
    )
    if not isinstance(entries, list):
        return []

    items: list[ContentItem] = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("type") != "tweet":
            continue
        tweet = (entry.get("content") or {}).get("tweet")
        if not isinstance(tweet, dict):
            continue
        # 跳过转推
        if tweet.get("retweeted_status") or tweet.get("retweeted_status_result"):
            continue
        id_str = str(tweet.get("id_str") or tweet.get("conversation_id_str") or "").strip()
        screen_name = str((tweet.get("user") or {}).get("screen_name") or "").strip()
        published_at = _parse_x_time(tweet.get("created_at"))
        if not id_str or not screen_name or not published_at:
            continue

        raw_text = tweet.get("full_text") or tweet.get("text") or ""
        text = html_to_text(raw_text)
        # 若有引用帖,附加其正文便于分类与摘要理解上下文
        quoted = tweet.get("quoted_tweet")
        if isinstance(quoted, dict):
            q_text = html_to_text(quoted.get("full_text") or quoted.get("text") or "")
            if q_text:
                text = f"{text} {q_text}".strip()

        if not text:
            continue

        canonical_url = f"https://x.com/{screen_name}/status/{id_str}"
        title = text[:140] + ("…" if len(text) > 140 else "")
        items.append(
            ContentItem(
                id=_entry_id({"id": canonical_url, "link": canonical_url}, config.name),
                title=title,
                url=canonical_url,
                content=text,
                author=screen_name,
                published_at=published_at,
                category=config.category,
                metadata={
                    "feed_url": config.url,
                    "source_name": config.name,
                    "handle": screen_name,
                },
            )
        )
    return items


class XSource:
    """X 账号时间线源:按通道顺序尝试(FxEmbed RSS/Atom → Twitter Syndication),任一成功即返回本人帖子。

    示例:
        cfg = RSSSourceConfig(name="OpenAI", url="https://fixupx.com/OpenAI/feed.xml", category="x/labs")
        source = XSource(cfg, client)
        items = await source.fetch()  # 仅 OpenAI 本人帖子,url 为 x.com 永久链接
    """

    def __init__(
        self,
        config: RSSSourceConfig,
        http_client: httpx.AsyncClient,
        *,
        breaker: HostCircuitBreaker | None = None,
        request_delay: float = _X_REQUEST_DELAY,
        retry_delay: float = _X_RETRY_DELAY,
        rounds: int = _X_ROUNDS,
    ):
        self.config = config
        self.client = http_client
        self.handle = x_handle(config.url) or ""
        self.breaker = breaker
        self.request_delay = request_delay
        self.retry_delay = retry_delay
        self.rounds = rounds

    @property
    def category(self) -> str:
        """源归入的分类路径(如 "x/labs")。"""
        return self.config.category

    def feed_urls(self) -> list[str]:
        """候选通道地址:FxEmbed RSS/Atom 在前,Twitter 官方 Syndication 在后。"""
        return [
            f"https://fxtwitter.com/{self.handle}/feed.xml",
            f"https://fixupx.com/{self.handle}/feed.xml",
            f"https://fxtwitter.com/{self.handle}/feed.atom.xml",
            _X_SYNDICATION_URL.format(handle=self.handle),
        ]

    async def fetch(self) -> list[ContentItem]:
        """依次尝试未熔断的候选通道,返回账号本人的帖子;全部失败返回空列表(不抛异常)。"""
        for round_no in range(self.rounds):
            if round_no and self.retry_delay > 0:
                await asyncio.sleep(self.retry_delay)
            attempted = False
            for url in self.feed_urls():
                host = urlsplit(url).hostname or ""
                if self.breaker and self.breaker.is_open(host):
                    continue
                attempted = True
                if self.request_delay > 0:
                    await asyncio.sleep(self.request_delay)
                items = await self._try(url, host)
                if items is None:
                    continue
                own = keep_own_posts(items, self.handle)
                if own:
                    return own
                logger.info("X feed %s 没有 @%s 本人帖子", url, self.handle)
            if not attempted:
                break
        logger.warning("X 源 %s 全部尝试失败(@%s)", self.config.name, self.handle)
        return []

    async def _try(self, url: str, host: str) -> list[ContentItem] | None:
        """请求单个候选地址:429 记入熔断器,失败或空结果返回 None 供调用方尝试下一通道。"""
        is_syndication = host == _X_SYNDICATION_HOST
        headers = _SYNDICATION_HEADERS if is_syndication else _HEADERS
        try:
            response = await self.client.get(
                url, follow_redirects=True, headers=headers, timeout=_X_TIMEOUT
            )
            if response.status_code == 429:
                if self.breaker:
                    self.breaker.record_rate_limit(host)
                logger.info("X feed %s 触发 429 限流", url)
                return None
            response.raise_for_status()
            if self.breaker:
                self.breaker.record_success(host)
            items = (
                parse_syndication(response.text, self.config)
                if is_syndication
                else parse_feed(response.text, self.config)
            )
        except Exception as e:
            logger.info("X feed %s 失败:%s", url, e)
            return None
        return items or None
