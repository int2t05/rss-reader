"""RSS 源抓取器:httpx 抓 feed → feedparser 解析(无日期条目跳过)→ ContentItem 列表,支持 ${VAR} 展开。"""

from __future__ import annotations

import calendar
import hashlib
import logging
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

import feedparser
import httpx

from src.models import ContentItem, RSSSourceConfig
from src.utils.env import expand_env

logger = logging.getLogger(__name__)

# 浏览器 UA:部分源(YouTube/Reddit)拒绝默认 httpx UA,返回 404/403
_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; rss-reader/1.0; +https://github.com/int2t05/rss-reader)"}

# 这些标签只起换行作用,正文里不需要;script/style 的内容直接丢弃
_BLOCK_TAGS = frozenset(
    {"p", "br", "div", "li", "blockquote", "tr", "td", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "section", "article"}
)
_DROP_TAGS = frozenset({"script", "style"})


class _HTMLToText(HTMLParser):
    """把 feed 里的 HTML 片段压成纯文本,供 LLM prompt 与去重使用。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in _DROP_TAGS:
            self._skip += 1
        elif tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _DROP_TAGS:
            self._skip = max(self._skip - 1, 0)
        elif tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._parts.append(data)

    def text(self) -> str:
        return " ".join("".join(self._parts).split())


def html_to_text(value: str) -> str:
    """HTML 片段转单行纯文本(实体解码、折叠空白);解析失败时退回原串。"""
    parser = _HTMLToText()
    try:
        parser.feed(value or "")
        parser.close()
    except Exception as e:  # 损坏的 HTML 不应让整源失败
        logger.debug("HTML 解析失败,保留原文:%s", e)
        return " ".join((value or "").split())
    return parser.text()


def _parse_date(entry: dict) -> datetime | None:
    """解析发布日期,优先 struct_time,回退 RFC2822,无时区补 UTC;字段回退链 published → updated → created。"""
    for field in ("published", "updated", "created"):
        if field not in entry:
            continue
        try:
            parsed_field = f"{field}_parsed"
            if entry.get(parsed_field):
                return datetime.fromtimestamp(calendar.timegm(entry[parsed_field]), tz=UTC)
            date_str = entry[field]
            if not isinstance(date_str, str):
                continue
            parsed = parsedate_to_datetime(date_str)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            return parsed
        except Exception:
            continue
    return None


def _extract_content(entry: dict) -> str:
    """提取正文:summary → description → content[0].value,统一转纯文本。"""
    if "summary" in entry:
        raw = entry.summary or ""
    elif "description" in entry:
        raw = entry.description or ""
    elif "content" in entry and entry.content:
        raw = entry.content[0].get("value", "") or ""
    else:
        raw = ""
    return html_to_text(raw)


def _entry_id(entry: dict, source_name: str) -> str:
    """生成稳定唯一 ID:源名 slug + entry 标识(id/link,回退 title+发布时间+正文)哈希。

    源名作前缀不受 RSSHub base_url 变更影响;id/link 缺失时回退内容指纹避免碰撞。
    """
    entry_id = entry.get("id") or entry.get("link") or ""
    if not entry_id:
        title = entry.get("title", "")
        published = entry.get("published", entry.get("updated", ""))
        content_prefix = (_extract_content(entry) or "")[:200]
        entry_id = f"{title}|{published}|{content_prefix}"
    entry_hash = hashlib.sha256(entry_id.encode("utf-8")).hexdigest()[:16]
    source_slug = re.sub(r"[^\w]", "_", source_name) or "source"
    return f"rss_{source_slug}_{entry_hash}"


def parse_feed(text: str, config: RSSSourceConfig) -> list[ContentItem]:
    """把 feed 文本解析为 ContentItem 列表(纯函数,不联网)。

    无日期的条目跳过;feed 当前全部条目都返回,不做时间窗过滤也不截断。
    """
    items: list[ContentItem] = []
    for entry in feedparser.parse(text).entries:
        published_at = _parse_date(entry)
        if not published_at:
            continue
        items.append(
            ContentItem(
                id=_entry_id(entry, config.name),
                title=html_to_text(entry.get("title", "")) or "Untitled",
                url=entry.get("link", config.url),
                content=_extract_content(entry),
                author=entry.get("author") or config.name,
                published_at=published_at,
                category=config.category,  # 源级 category hint
                metadata={
                    "feed_name": config.name,
                    "tags": [tag.term for tag in entry.get("tags", []) or []],
                },
            )
        )
    return items


class RSSSource:
    """RSS/Atom 源:配置驱动,用 feedparser 解析,支持 ${VAR} 环境变量展开。"""

    def __init__(self, config: RSSSourceConfig, http_client: httpx.AsyncClient):
        self.config = config
        self.client = http_client

    @property
    def category(self) -> str:
        """源归入的分类路径(如 "ai-research/ai-vendor")。"""
        return self.config.category

    async def fetch(self) -> list[ContentItem]:
        """抓取 feed 当前全部条目,返回全部(不按时间过滤,不截断)。

        RSS feed 本身即消息队列:时效性过滤与已处理判定都不在 Source 层做——
        DedupStore 过滤已处理项(断点续传),每源每轮处理上限由编排层控制。
        单源失败返回空列表,不抛异常。
        """
        try:
            response = await self.client.get(
                expand_env(self.config.url), follow_redirects=True, headers=_HEADERS
            )
            response.raise_for_status()
        except httpx.HTTPError as e:
            logger.warning("HTTP error fetching RSS %s: %s", self.config.name, e)
            return []
        try:
            return parse_feed(response.text, self.config)
        except Exception as e:
            logger.warning("Error parsing RSS %s: %s", self.config.name, e)
            return []
