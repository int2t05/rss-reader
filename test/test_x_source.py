"""X 账号时间线源测试:用真实抓取的 FxEmbed feed 样本验证解析与「只保留本人帖子」。

样本 test/fixtures/x_timeline.xml 取自 2026-12-14 抓取的 @DrJimFan 时间线(前 24 条本人帖子 + 3 条转推)。
"""

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from src.models import ContentItem, RSSSourceConfig
from src.sources.rss import parse_feed
from src.sources.x import XSource, keep_own_posts, x_handle

FIXTURE = Path(__file__).parent / "fixtures" / "x_timeline.xml"


def _config(handle: str = "DrJimFan") -> RSSSourceConfig:
    """构造 X 源配置。"""
    return RSSSourceConfig(name="Jim Fan", url=f"https://fixupx.com/{handle}/feed.xml", category="x/people")


def _fixture_items() -> list[ContentItem]:
    """把样本 feed 解析为条目(未过滤)。"""
    return parse_feed(FIXTURE.read_text(encoding="utf-8"), _config())


def test_x_handle_from_mirror_hosts():
    """两个镜像域名都能解析出账号名。"""
    assert x_handle("https://fixupx.com/OpenAI/feed.xml") == "OpenAI"
    assert x_handle("https://fxtwitter.com/karpathy/feed.xml") == "karpathy"


def test_x_handle_ignores_other_urls():
    """非 X feed 返回 None。"""
    assert x_handle("https://hnrss.org/frontpage") is None
    assert x_handle("https://example.com/OpenAI/feed.xml") is None
    assert x_handle("https://fixupx.com/") is None


def test_feed_urls_mirrors_then_fallback():
    """候选地址:两个镜像域名在前,独立备用 RSS 在后。"""
    source = XSource(_config("OpenAI"), http_client=None)  # type: ignore[arg-type]
    assert source.feed_urls() == [
        "https://fixupx.com/OpenAI/feed.xml",
        "https://fxtwitter.com/OpenAI/feed.xml",
        "https://teapawt.org/OpenAI/rss",
    ]
    assert source.category == "x/people"


def test_fixture_contains_own_posts_and_reposts():
    """样本本身包含本人帖子与转推两类(转推链接指向其他账号)。"""
    items = _fixture_items()
    assert len(items) == 27
    assert any(it.url.startswith("https://x.com/DrJimFan/status/") for it in items)
    assert any(not it.url.startswith("https://x.com/DrJimFan/status/") for it in items)


def test_keep_own_posts_filters_reposts():
    """只保留本人帖子,转推全部剔除。"""
    own = keep_own_posts(_fixture_items(), "DrJimFan")
    assert len(own) == 24
    assert all(it.url.startswith("https://x.com/DrJimFan/status/") for it in own)


def test_keep_own_posts_sets_handle_and_canonical_url():
    """本人帖子的链接统一为 x.com 永久链接,并记录 @账号。"""
    own = keep_own_posts(_fixture_items(), "drjimfan")  # 账号名大小写不敏感
    first = own[0]
    assert first.metadata["handle"] == "DrJimFan"
    assert first.source_label == "Jim Fan (@DrJimFan)"
    assert first.url.startswith("https://x.com/DrJimFan/status/")


def test_keep_own_posts_rejects_other_hosts():
    """链接不是 X 域名的一律剔除。"""
    item = ContentItem(
        id="x",
        title="伪装",
        url="https://example.com/DrJimFan/status/1",
        content="",
        author="",
        published_at=datetime.now(UTC),
    )
    assert keep_own_posts([item], "DrJimFan") == []


def test_parsed_x_post_content_is_plain_text():
    """帖子正文转成纯文本:无 HTML 标签,引用帖的文字保留。"""
    own = keep_own_posts(_fixture_items(), "DrJimFan")
    assert all("<" not in it.content for it in own)
    assert any("blockquote" not in it.content and len(it.content) > 40 for it in own)


@pytest.mark.network
async def test_fetch_real_x_feed_returns_only_own_posts():
    """真实抓取 FxEmbed:服务偶发失败时返回空列表,成功时只含本人帖子。"""
    async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
        source = XSource(_config("OpenAI"), client)
        items = await source.fetch()
    assert all(it.url.startswith("https://x.com/OpenAI/status/") for it in items)
    assert all(it.metadata.get("handle") == "OpenAI" for it in items)
