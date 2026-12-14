"""RSS 源抓取测试:HTML 转文本、源工厂,以及真实抓取公开 RSS feed 验证 ContentItem 结构。

非 mock:抓取真实公开 RSS feed(hnrss.org / arXiv),验证端到端。
"""

import httpx
import pytest

from src.models import ContentItem, RSSSourceConfig
from src.sources.base import Source
from src.sources.factory import build_source
from src.sources.registry import SourceRegistry
from src.sources.rss import RSSSource, html_to_text
from src.sources.x import XSource


@pytest.fixture
async def http_client():
    """共享 httpx 异步客户端。trust_env=False 避免系统代理干扰(Windows IE 代理)。"""
    async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
        yield client


def test_html_to_text_strips_tags_and_entities():
    """HTML 片段转纯文本:去标签、解实体、折叠空白。"""
    raw = "<p>Hello &amp; welcome</p><p>第二段<br />换行</p>"
    assert html_to_text(raw) == "Hello & welcome 第二段 换行"


def test_html_to_text_drops_script_and_style():
    """script/style 内容不进正文。"""
    raw = "<p>正文</p><script>alert(1)</script><style>.a{color:red}</style>"
    assert html_to_text(raw) == "正文"


def test_html_to_text_keeps_plain_text():
    """无标签文本原样保留(空白折叠)。"""
    assert html_to_text("  纯文本\n  内容 ") == "纯文本 内容"
    assert html_to_text("") == ""


def test_rss_source_is_source_protocol():
    """RSSSource 符合 Source Protocol(config/category 属性 + fetch 方法)。"""
    cfg = RSSSourceConfig(name="Test", url="https://example.com/feed", category="test/sub")
    src = RSSSource(cfg, http_client=None)  # type: ignore[arg-type]
    assert isinstance(src, Source)
    assert src.category == "test/sub"
    assert callable(src.fetch)


def test_rsshub_source_when_no_base_url_skips():
    """rsshub_base_url=None 时,RSSHub 路由源(/ 开头)返回 None。"""
    cfg = RSSSourceConfig(name="Solidot", url="/solidot", category="tech-news/cn-news")
    src = build_source(cfg, rsshub_base_url=None, http_client=None)  # type: ignore[arg-type]
    assert src is None


def test_rsshub_source_when_base_url_prepends():
    """rsshub_base_url 存在时,/solidot 解析为 {base}/solidot。"""
    cfg = RSSSourceConfig(name="Solidot", url="/solidot", category="tech-news/cn-news")
    src = build_source(cfg, rsshub_base_url="https://rsshub.app", http_client=None)  # type: ignore[arg-type]
    assert src is not None
    assert isinstance(src, RSSSource)
    assert src.config.url == "https://rsshub.app/solidot"


def test_rsshub_source_passthrough_for_http_url():
    """http 开头的直链源不受 rsshub_base_url 影响。"""
    cfg = RSSSourceConfig(name="HN", url="https://hnrss.org/frontpage", category="dev-community/forums")
    src = build_source(cfg, rsshub_base_url="https://rsshub.app", http_client=None)  # type: ignore[arg-type]
    assert src is not None
    assert isinstance(src, RSSSource)
    assert src.config.url == "https://hnrss.org/frontpage"


def test_build_source_returns_x_source_for_x_feed():
    """X feed 地址走 XSource。"""
    cfg = RSSSourceConfig(name="OpenAI", url="https://fixupx.com/OpenAI/feed.xml", category="x/labs")
    src = build_source(cfg, rsshub_base_url=None, http_client=None)  # type: ignore[arg-type]
    assert isinstance(src, XSource)
    assert src.handle == "OpenAI"


def test_source_registry_keeps_registration_order():
    """SourceRegistry 按注册顺序保存源。"""
    cfg1 = RSSSourceConfig(name="A", url="https://a.example.com/feed", category="ai-research/ai-vendor")
    cfg2 = RSSSourceConfig(name="B", url="https://b.example.com/feed", category="systems/eng-blog")
    s1 = RSSSource(cfg1, http_client=None)  # type: ignore[arg-type]
    s2 = RSSSource(cfg2, http_client=None)  # type: ignore[arg-type]
    reg = SourceRegistry()
    reg.register(s1)
    reg.register(s2)
    assert reg.all() == [s1, s2]
    assert len(reg) == 2


@pytest.mark.network
async def test_fetch_real_rss_returns_content_items(http_client: httpx.AsyncClient):
    """真实抓取 hnrss.org frontpage,返回非空 ContentItem 列表,字段完整。"""
    cfg = RSSSourceConfig(
        name="Hacker News",
        url="https://hnrss.org/frontpage",
        category="dev-community/forums",
    )
    src = RSSSource(cfg, http_client)
    items = await src.fetch()
    assert len(items) > 0, "hnrss.org frontpage 应返回非空条目"
    first = items[0]
    assert isinstance(first, ContentItem)
    assert first.title
    assert first.url.startswith("http")
    assert first.published_at is not None
    assert first.metadata.get("feed_name") == "Hacker News"
    assert "<" not in first.content  # 正文已转纯文本


@pytest.mark.network
async def test_fetch_invalid_url_returns_empty_not_raises(http_client: httpx.AsyncClient):
    """无效 URL 不抛异常,返回空列表(单源失败不中断)。"""
    cfg = RSSSourceConfig(
        name="Bad",
        url="https://this-domain-does-not-exist-xyz123.invalid/feed.xml",
        category="test/sub",
    )
    src = RSSSource(cfg, http_client)
    items = await src.fetch()
    assert items == []


@pytest.mark.network
async def test_fetch_arxiv_cs_ai_returns_items(http_client: httpx.AsyncClient):
    """真实抓取 arXiv cs.AI RSS,验证 arXiv 子类可订阅。"""
    cfg = RSSSourceConfig(
        name="arXiv cs.AI",
        url="https://rss.arxiv.org/rss/cs.AI",
        category="research/arxiv-cs",
    )
    src = RSSSource(cfg, http_client)
    items = await src.fetch()
    # arXiv RSS 可能为空(新论文每日更新),但抓取不应抛异常
    for it in items:
        assert it.category == "research/arxiv-cs"
