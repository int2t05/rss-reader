"""模型层测试:配置模型、ContentItem、ContentAnalysis、CategoryConfig。"""
from datetime import UTC, datetime

from src.models import (
    AIConfig,
    CategoryConfig,
    ContentAnalysis,
    ContentItem,
    DigestConfig,
    ItemProcessing,
    RSSSourceConfig,
)


def test_content_item_minimal():
    """ContentItem 最小字段可构造。"""
    item = ContentItem(
        id="rss_test_abc",
        title="测试标题",
        url="https://example.com/post",
        content="正文",
        author="作者",
        published_at=datetime(2026, 9, 17, tzinfo=UTC),
    )
    assert item.category is None
    assert item.metadata == {}
    assert item.processing is None


def test_content_item_with_category_hint_and_metadata():
    """源级 category hint 与 metadata 可携带。"""
    item = ContentItem(
        id="rss_test_abc",
        title="测试",
        url="https://example.com/post",
        content="正文",
        author="作者",
        published_at=datetime(2026, 9, 17, tzinfo=UTC),
        category="ai-research/ai-vendor",
        metadata={"feed_name": "Anthropic", "tags": ["llm", "safety"]},
    )
    assert item.category == "ai-research/ai-vendor"
    assert item.metadata["tags"] == ["llm", "safety"]


def test_source_falls_back_to_item_id():
    """没有 feed_name 时来源标识退回条目 ID,视为独立来源。"""
    item = ContentItem(
        id="rss_test_abc",
        title="测试",
        url="https://example.com/post",
        content="正文",
        author="作者",
        published_at=datetime(2026, 9, 17, tzinfo=UTC),
    )
    assert item.source == "rss_test_abc"
    assert item.source_label == "Unknown"


def test_source_label_appends_x_handle():
    """X 帖子的来源显示名附带 @账号。"""
    item = ContentItem(
        id="rss_x_abc",
        title="测试",
        url="https://x.com/OpenAI/status/1",
        content="正文",
        author="OpenAI",
        published_at=datetime(2026, 9, 17, tzinfo=UTC),
        metadata={"feed_name": "OpenAI", "handle": "OpenAI"},
    )
    assert item.source == "OpenAI"
    assert item.source_label == "OpenAI (@OpenAI)"


def test_rss_source_config_defaults():
    """RSSSourceConfig enabled 默认 True。"""
    cfg = RSSSourceConfig(
        name="Anthropic News",
        url="https://www.anthropic.com/news/rss.xml",
        category="ai-research/ai-vendor",
    )
    assert cfg.enabled is True


def test_rss_source_config_disabled():
    """enabled 可被显式关闭。"""
    cfg = RSSSourceConfig(
        name="Dead Feed",
        url="https://example.com/feed.xml",
        category="tech-news/cn-news",
        enabled=False,
    )
    assert cfg.enabled is False


def test_category_config_reserved_finance_disabled():
    """财经预留分类 enabled 默认 False。"""
    cfg = CategoryConfig(
        name="finance",
        enabled=False,
        display_name="财经",
        threshold=6.0,
        digest_limit=3,
        children=[],
    )
    assert cfg.enabled is False
    assert cfg.display_name == "财经"


def test_category_config_with_children():
    """ai-research 分类含三个子类。"""
    cfg = CategoryConfig(
        name="ai-research",
        enabled=True,
        display_name="AI 研究",
        threshold=7.0,
        digest_limit=5,
        children=["ai-vendor", "ai-researcher", "ai-papers"],
    )
    assert len(cfg.children) == 3
    assert cfg.threshold == 7.0


def test_content_analysis_score_and_tags():
    """Tier1 输出:分类路径 + 分数 + 摘要 + 标签。"""
    analysis = ContentAnalysis(
        category_path="ai-research/ai-papers",
        score=8.5,
        summary="一句话摘要",
        tags=["llm", "reasoning"],
    )
    assert analysis.score == 8.5
    assert analysis.tags == ["llm", "reasoning"]
    assert analysis.failed is False


def test_item_processing_holds_tier1_analysis():
    """ItemProcessing 容纳 Tier1 分析结果。"""
    proc = ItemProcessing(
        analysis=ContentAnalysis(
            category_path="research/arxiv-cs",
            score=7.0,
            summary="新论文",
            tags=["transformer"],
        ),
    )
    assert proc.analysis is not None
    assert proc.analysis.score == 7.0


def test_digest_config_defaults():
    """阅读预算默认值:每日 20 条、单一来源 2 条、必读 3 条。"""
    cfg = DigestConfig()
    assert cfg.daily_limit == 20
    assert cfg.max_per_source == 2
    assert cfg.must_read == 3


def test_ai_config_never_holds_key():
    """AI 配置只存环境变量名,默认值不含密钥。"""
    cfg = AIConfig()
    assert cfg.api_key_env == "OPENAI_API_KEY"
    assert not hasattr(cfg, "api_key")
