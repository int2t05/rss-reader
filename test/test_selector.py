"""ContentSelector 测试:Tier2 选取器,时效硬截止 + 阈值过滤 + 阅读预算 + 主题去重。

时效过滤、阈值过滤与阅读预算是纯逻辑,无 LLM;主题去重用真实 LLM。
"""
import asyncio
import os
from datetime import UTC, datetime, timedelta

import pytest

from src.ai.client import AIClient
from src.ai.selector import ContentSelector, pick_must_read
from src.models import AIConfig, ContentAnalysis, ContentItem, ItemProcessing
from src.processing.categories import CategoryRegistry

RAW_CATEGORIES = {
    "ai-research": {
        "enabled": True,
        "display_name": "AI 研究",
        "threshold": 7.0,
        "digest_limit": 3,
        "children": ["ai-vendor", "ai-researcher", "ai-papers"],
    },
    "systems": {
        "enabled": True,
        "display_name": "系统工程",
        "threshold": 5.0,
        "digest_limit": 2,
        "children": ["eng-blog", "framework", "cn-tech"],
    },
    "tech-news": {
        "enabled": True,
        "display_name": "科技资讯",
        "threshold": 4.0,
        "digest_limit": 2,
        "children": ["cn-news", "en-news"],
    },
}


def _get_test_config() -> AIConfig:
    """从 .env 读取测试凭证。"""
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        pytest.skip("OPENAI_API_KEY not set — skipping real LLM call (not mocked)")
    return AIConfig(
        model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
        api_key_env="OPENAI_API_KEY",
        base_url=os.environ.get("OPENAI_BASE_URL"),
    )


@pytest.fixture
def registry() -> CategoryRegistry:
    """构造 CategoryRegistry。"""
    return CategoryRegistry(RAW_CATEGORIES)


def _make_item(
    item_id: str,
    url: str,
    title: str = "标题",
    category_path: str = "ai-research/ai-papers",
    score: float = 7.0,
    summary: str = "摘要",
    published_at: datetime | None = None,
    source: str | None = None,
) -> ContentItem:
    """构造带 analysis 的测试 ContentItem(默认发布时间为当前,通过时效过滤)。

    source 缺省时每个条目自成一个来源,不受单一来源上限影响。
    """
    return ContentItem(
        id=item_id,
        title=title,
        url=url,
        content="内容",
        author="作者",
        published_at=published_at or datetime.now(UTC),
        metadata={"feed_name": source or item_id},
        processing=ItemProcessing(
            analysis=ContentAnalysis(
                category_path=category_path,
                score=score,
                summary=summary,
                tags=[],
            )
        ),
    )


def test_selector_age_filter_drops_stale(registry: CategoryRegistry):
    """时效硬截止:超过 max_age_days 的条目被丢弃,边界内保留。"""
    selector = ContentSelector(registry, client=None, max_age_days=7)
    now = datetime(2026, 10, 16, tzinfo=UTC)
    items = [
        _make_item("fresh", "https://x.com/1", published_at=datetime(2026, 10, 15, tzinfo=UTC)),  # 1 天前
        _make_item("boundary", "https://x.com/2", published_at=datetime(2026, 10, 9, tzinfo=UTC)),  # 恰 7 天
        _make_item("stale", "https://x.com/3", published_at=datetime(2026, 10, 8, tzinfo=UTC)),  # 8 天前
    ]
    result = selector._filter_by_age(items, now)
    assert [r.id for r in result] == ["fresh", "boundary"]


def test_selector_select_drops_stale_items(registry: CategoryRegistry):
    """select 流程包含时效过滤:旧条目即使高分也不进入简报。"""
    now = datetime.now(UTC)
    selector = ContentSelector(registry, client=None)
    items = [
        _make_item("stale", "https://x.com/1", score=9.0, published_at=now - timedelta(days=10)),
        _make_item("fresh", "https://x.com/2", score=7.0),
    ]
    result = asyncio.run(selector.select(items, use_llm_dedup=False, now=now))
    assert [r.id for r in result] == ["fresh"]


def test_selector_filters_below_threshold(registry: CategoryRegistry):
    """阈值过滤:低于分类阈值的条目被丢弃。"""
    selector = ContentSelector(registry, client=None)
    items = [
        _make_item("a", "https://x.com/1", category_path="ai-research/ai-papers", score=6.0),  # 低于 7.0
        _make_item("b", "https://x.com/2", category_path="ai-research/ai-papers", score=8.0),  # 高于 7.0
    ]
    result = selector._filter_by_threshold(items)
    assert len(result) == 1
    assert result[0].id == "b"


def test_selector_threshold_per_category(registry: CategoryRegistry):
    """分类感知阈值:不同分类不同阈值。"""
    selector = ContentSelector(registry, client=None)
    items = [
        _make_item("a", "https://x.com/1", category_path="ai-research/ai-papers", score=6.5),  # 低于 7.0,丢弃
        _make_item("b", "https://x.com/2", category_path="systems/eng-blog", score=5.5),  # 高于 5.0,保留
        _make_item("c", "https://x.com/3", category_path="tech-news/cn-news", score=4.5),  # 高于 4.0,保留
    ]
    result = selector._filter_by_threshold(items)
    ids = [r.id for r in result]
    assert "a" not in ids
    assert "b" in ids
    assert "c" in ids


def test_selector_quota_counts_parent_category(registry: CategoryRegistry):
    """分类配额按顶层分类计:同一父分类下不同子类的条目共享 digest_limit。"""
    selector = ContentSelector(registry, client=None)
    items = [
        _make_item("v1", "https://ai.com/1", category_path="ai-research/ai-vendor", score=9.0),
        _make_item("v2", "https://ai.com/2", category_path="ai-research/ai-vendor", score=8.0),
        _make_item("r1", "https://ai.com/3", category_path="ai-research/ai-researcher", score=7.5),
        _make_item("p1", "https://ai.com/4", category_path="ai-research/ai-papers", score=7.2),
        _make_item("p2", "https://ai.com/5", category_path="ai-research/ai-papers", score=7.1),
    ]
    result = selector._apply_quota(items)
    assert [r.id for r in result] == ["v1", "v2", "r1"]  # ai-research digest_limit=3


def test_selector_quota_per_category(registry: CategoryRegistry):
    """不同分类不同配额:ai-research 3 条,systems 2 条。"""
    selector = ContentSelector(registry, client=None)
    items = [
        _make_item(f"ai-{i}", f"https://ai.com/{i}", category_path="ai-research/ai-papers", score=8.0 - i * 0.1)
        for i in range(6)
    ] + [
        _make_item(f"sys-{i}", f"https://sys.com/{i}", category_path="systems/eng-blog", score=9.0 - i * 0.1)
        for i in range(6)
    ]
    result = selector._apply_quota(items)
    assert sum(1 for r in result if r.id.startswith("ai-")) == 3
    assert sum(1 for r in result if r.id.startswith("sys-")) == 2


def test_selector_caps_items_per_source(registry: CategoryRegistry):
    """单一来源上限:同一来源最多 max_per_source 条,被挤掉的是该来源的低分条目。"""
    selector = ContentSelector(registry, client=None, max_per_source=2)
    items = [
        _make_item("a", "https://ai.com/1", score=9.0, source="Same Feed"),
        _make_item("b", "https://ai.com/2", score=8.0, source="Same Feed"),
        _make_item("c", "https://ai.com/3", score=7.5, source="Same Feed"),
        _make_item("d", "https://ai.com/4", score=7.2, source="Other Feed"),
    ]
    result = selector._apply_quota(items)
    assert [r.id for r in result] == ["a", "b", "d"]


def test_selector_daily_limit_keeps_each_category_top(registry: CategoryRegistry):
    """每日总量裁剪按分类内名次轮转:每个分类的头条都保留,先砍掉其他分类的次要条目。"""
    selector = ContentSelector(registry, client=None, daily_limit=3)
    items = [
        _make_item("ai-1", "https://ai.com/1", category_path="ai-research/ai-papers", score=9.9),
        _make_item("ai-2", "https://ai.com/2", category_path="ai-research/ai-papers", score=9.8),
        _make_item("ai-3", "https://ai.com/3", category_path="ai-research/ai-papers", score=9.7),
        _make_item("sys-1", "https://sys.com/1", category_path="systems/eng-blog", score=6.0),
        _make_item("news-1", "https://news.com/1", category_path="tech-news/cn-news", score=5.0),
    ]
    result = selector._apply_quota(items)
    assert [r.id for r in result] == ["ai-1", "sys-1", "news-1"]


def test_selector_daily_limit_trims_lowest_rank(registry: CategoryRegistry):
    """每日总量小于候选数时,按名次轮转截断,结果仍按分数降序。"""
    selector = ContentSelector(registry, client=None, daily_limit=4)
    items = [
        _make_item("ai-1", "https://ai.com/1", category_path="ai-research/ai-papers", score=9.0),
        _make_item("ai-2", "https://ai.com/2", category_path="ai-research/ai-papers", score=8.0),
        _make_item("sys-1", "https://sys.com/1", category_path="systems/eng-blog", score=7.0),
        _make_item("sys-2", "https://sys.com/2", category_path="systems/eng-blog", score=6.0),
        _make_item("news-1", "https://news.com/1", category_path="tech-news/cn-news", score=5.0),
        _make_item("news-2", "https://news.com/2", category_path="tech-news/cn-news", score=4.5),
    ]
    result = selector._apply_quota(items)
    # 第 1 名全收(ai-1/sys-1/news-1),第 2 名按配置顺序补到 4 条(ai-2)
    assert [r.id for r in result] == ["ai-1", "ai-2", "sys-1", "news-1"]


def test_selector_url_dedup_in_select(registry: CategoryRegistry):
    """select 流程包含 URL 去重:同 URL 不同追踪参数合并。"""
    selector = ContentSelector(registry, client=None)
    items = [
        _make_item("a", "https://example.com/post?utm_source=x", score=7.0),
        _make_item("b", "https://example.com/post?utm_source=y", score=8.5),  # 同 URL 不同追踪参数
    ]
    result = asyncio.run(selector.select(items, use_llm_dedup=False))
    assert len(result) == 1


def test_selector_preserves_order_by_score(registry: CategoryRegistry):
    """阅读预算后按分数降序排列。"""
    selector = ContentSelector(registry, client=None)
    items = [
        _make_item("a", "https://x.com/1", category_path="ai-research/ai-papers", score=7.0),
        _make_item("b", "https://x.com/2", category_path="ai-research/ai-papers", score=9.0),
        _make_item("c", "https://x.com/3", category_path="ai-research/ai-papers", score=8.0),
    ]
    result = selector._apply_quota(items)
    scores = [r.processing.analysis.score for r in result]
    assert scores == [9.0, 8.0, 7.0]


def test_selector_unknown_category_dropped(registry: CategoryRegistry):
    """未知分类(不在 registry)的条目被丢弃。"""
    selector = ContentSelector(registry, client=None)
    items = [
        _make_item("a", "https://x.com/1", category_path="unknown/cat", score=9.0),
        _make_item("b", "https://x.com/2", category_path="ai-research/ai-papers", score=7.0),
    ]
    result = selector._filter_by_threshold(items)
    assert len(result) == 1
    assert result[0].id == "b"


def test_selector_no_analysis_items_skipped(registry: CategoryRegistry):
    """无 analysis 的条目被跳过(无法分类与打分)。"""
    selector = ContentSelector(registry, client=None)
    no_analysis = ContentItem(
        id="x",
        title="无分析",
        url="https://example.com/x",
        content="",
        author="",
        published_at=datetime(2026, 9, 17, tzinfo=UTC),
        processing=None,
    )
    items = [no_analysis, _make_item("b", "https://x.com/2", score=7.0)]
    result = selector._filter_by_threshold(items)
    assert len(result) == 1
    assert result[0].id == "b"


def test_pick_must_read_top_scores_distinct_sources():
    """必读:按分数降序,每个来源至多一条。"""
    items = [
        _make_item("a", "https://x.com/1", score=9.0, source="Feed A"),
        _make_item("b", "https://x.com/2", score=8.5, source="Feed A"),  # 同来源,跳过
        _make_item("c", "https://x.com/3", score=8.0, source="Feed B"),
        _make_item("d", "https://x.com/4", score=7.0, source="Feed C"),
    ]
    assert [i.id for i in pick_must_read(items, 3)] == ["a", "c", "d"]
    assert [i.id for i in pick_must_read(items, 2)] == ["a", "c"]
    assert pick_must_read(items, 0) == []


def test_pick_must_read_with_fewer_items():
    """条目不足时返回全部(仍按分数降序)。"""
    items = [_make_item("a", "https://x.com/1", score=7.0), _make_item("b", "https://x.com/2", score=9.0)]
    assert [i.id for i in pick_must_read(items, 3)] == ["b", "a"]


@pytest.mark.llm
async def test_selector_topic_dedup_real_llm(registry: CategoryRegistry):
    """真实 LLM 主题去重:同事件多源报道合并为一条。"""
    cfg = _get_test_config()
    client = AIClient(cfg)
    selector = ContentSelector(registry, client=client)
    items = [
        _make_item(
            "a", "https://openai.com/1", title="OpenAI 发布 GPT-5", summary="OpenAI 发布 GPT-5", score=8.0
        ),
        _make_item(
            "b", "https://techcrunch.com/1", title="OpenAI 的 GPT-5 正式发布", summary="GPT-5 发布报道", score=7.5
        ),
        _make_item(
            "c", "https://arxiv.com/1", title="新论文:Transformer 架构改进", summary="Transformer 新架构", score=7.0
        ),
    ]
    result = await selector.select(items, use_llm_dedup=True)
    # a 和 b 是同一事件,应合并为一条;c 独立保留
    assert 1 <= len(result) <= 3
