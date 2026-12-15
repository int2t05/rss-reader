"""X 账号时间线源测试:用真实抓取的 FxEmbed feed 样本验证解析与「只保留本人帖子」。

样本 test/fixtures/x_timeline.xml 取自 2026-12-14 抓取的 @DrJimFan 时间线(前 24 条本人帖子 + 3 条转推)。
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from src.models import ContentItem, RSSSourceConfig
from src.sources.rss import parse_feed
from src.sources.x import (
    HostCircuitBreaker,
    XSource,
    keep_own_posts,
    parse_syndication,
    x_handle,
)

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
    """候选地址:FxEmbed RSS/Atom 镜像在前,Twitter Syndication 在后。"""
    source = XSource(_config("OpenAI"), http_client=None)  # type: ignore[arg-type]
    assert source.feed_urls() == [
        "https://fxtwitter.com/OpenAI/feed.xml",
        "https://fixupx.com/OpenAI/feed.xml",
        "https://fxtwitter.com/OpenAI/feed.atom.xml",
        "https://syndication.twitter.com/srv/timeline-profile/screen-name/OpenAI",
    ]
    assert source.category == "x/people"


def test_parse_syndication_filters_reposts_and_matches_fxembed_id():
    """Syndication 解析只保留本人帖子、附加引用帖正文,且去重 ID 与 FxEmbed 规范链接一致。"""
    sample_payload = {
        "props": {
            "pageProps": {
                "timeline": {
                    "entries": [
                        {
                            "type": "tweet",
                            "content": {
                                "tweet": {
                                    "id_str": "2118380814916559028",
                                    "full_text": "We released VFlash today.",
                                    "created_at": "Thu Nov 05 16:31:58 +0000 2026",
                                    "user": {"screen_name": "DrJimFan"},
                                    "quoted_tweet": {"full_text": "Quoted benchmark details."},
                                }
                            },
                        },
                        {
                            "type": "tweet",
                            "content": {
                                "tweet": {
                                    "id_str": "999999999",
                                    "full_text": "RT @other: reposted",
                                    "created_at": "Thu Nov 05 17:00:00 +0000 2026",
                                    "user": {"screen_name": "DrJimFan"},
                                    "retweeted_status": {"id_str": "888888888"},
                                }
                            },
                        },
                    ]
                }
            }
        }
    }
    html = f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(sample_payload)}</script></html>'
    items = keep_own_posts(parse_syndication(html, _config("DrJimFan")), "DrJimFan")
    assert len(items) == 1
    assert items[0].url == "https://x.com/DrJimFan/status/2118380814916559028"
    assert "Quoted benchmark details." in items[0].content
    assert items[0].metadata["handle"] == "DrJimFan"
    # 与 FxEmbed 样本里同一条推文的去重 ID 必须一致,避免跨通道重复消费
    fx_item = next(
        it for it in keep_own_posts(_fixture_items(), "DrJimFan")
        if it.url.endswith("/2118380814916559028")
    )
    assert items[0].id == fx_item.id


async def test_circuit_breaker_skips_host_after_consecutive_429():
    """同一主机连续 429 达阈值后在本轮熔断跳过,请求自动落到下一可用通道。"""
    hits: list[str] = []
    rss_xml = FIXTURE.read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        hits.append(request.url.host)
        if request.url.host == "fxtwitter.com":
            return httpx.Response(429, text="rate limited")
        if request.url.host == "fixupx.com":
            return httpx.Response(200, text=rss_xml)
        return httpx.Response(500, text="unexpected")

    breaker = HostCircuitBreaker(threshold=2)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        for _ in range(3):
            src = XSource(
                _config("DrJimFan"),
                client,
                breaker=breaker,
                request_delay=0,
                retry_delay=0,
                rounds=1,
            )
            items = await src.fetch()
            assert len(items) == 24

    # 仅前 2 次触发 fxtwitter.com 429,第 3 次起已熔断不再请求 fxtwitter.com
    assert hits.count("fxtwitter.com") == 2
    assert hits.count("fixupx.com") == 3
    assert breaker.is_open("fxtwitter.com") is True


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
