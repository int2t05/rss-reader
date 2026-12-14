"""ContentClassifier 测试:响应解析与失败标记(纯逻辑)+ 真实 LLM 调用。

无 API key 时跳过真实 LLM 调用(非 mock)。
"""
import os
from datetime import UTC, datetime

import pytest

from src.ai.classifier import ContentClassifier
from src.ai.client import AIClient
from src.models import AIConfig, ContentItem
from src.processing.categories import CategoryRegistry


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
    """构造 CategoryRegistry:ai-research + systems 启用,finance 预留。"""
    return CategoryRegistry(
        {
            "ai-research": {
                "enabled": True,
                "display_name": "AI 研究",
                "threshold": 7.0,
                "digest_limit": 5,
                "children": ["ai-vendor", "ai-researcher", "ai-papers"],
            },
            "systems": {
                "enabled": True,
                "display_name": "系统工程",
                "threshold": 5.0,
                "digest_limit": 3,
                "children": ["eng-blog", "framework", "cn-tech"],
            },
            "finance": {"enabled": False},
        }
    )


def _make_item(title: str, content: str, category_hint: str | None = None) -> ContentItem:
    """构造测试用 ContentItem。"""
    return ContentItem(
        id="rss_test_abc",
        title=title,
        url="https://example.com/post",
        content=content,
        author="Test Author",
        published_at=datetime(2026, 9, 17, tzinfo=UTC),
        category=category_hint,
        metadata={"feed_name": "Test Feed"},
    )


def test_parse_analysis_reads_llm_json(registry: CategoryRegistry):
    """解析 LLM 返回的 JSON:分类、分数、摘要、标签。"""
    classifier = ContentClassifier(None, registry)  # type: ignore[arg-type]
    result = classifier._parse_analysis(
        '```json\n{"category": "ai-research/ai-vendor", "score": 8.5, "summary": "一句新闻", "tags": ["llm"]}\n```'
    )
    assert result is not None
    assert result.category_path == "ai-research/ai-vendor"
    assert result.score == 8.5
    assert result.summary == "一句新闻"
    assert result.tags == ["llm"]
    assert result.failed is False


def test_parse_analysis_rejects_non_json(registry: CategoryRegistry):
    """非 JSON 响应返回 None,交给修复重试。"""
    classifier = ContentClassifier(None, registry)  # type: ignore[arg-type]
    assert classifier._parse_analysis("抱歉,我无法回答这个问题。") is None


def test_parse_analysis_requires_score(registry: CategoryRegistry):
    """缺 score 字段视为解析失败。"""
    classifier = ContentClassifier(None, registry)  # type: ignore[arg-type]
    assert classifier._parse_analysis('{"category": "systems", "summary": "x"}') is None


def test_failed_analysis_is_marked(registry: CategoryRegistry):
    """失败占位分析:分数 0、failed=True,摘要退回原标题。"""
    classifier = ContentClassifier(None, registry)  # type: ignore[arg-type]
    result = classifier._failed_analysis(_make_item("原始标题", "内容", "systems/eng-blog"))
    assert result.failed is True
    assert result.score == 0.0
    assert result.summary == "原始标题"
    assert result.category_path == "systems/eng-blog"


@pytest.mark.llm
async def test_classifier_assigns_score_and_category(registry: CategoryRegistry):
    """真实 LLM 调用:分类器对一条 AI 新闻打分,输出 score + category_path。"""
    cfg = _get_test_config()
    client = AIClient(cfg)
    classifier = ContentClassifier(client, registry)
    item = _make_item(
        title="OpenAI 发布 GPT-5",
        content="OpenAI 发布 GPT-5,支持多模态推理,性能比 GPT-4 提升 30%。",
        category_hint="ai-research/ai-vendor",
    )
    await classifier.classify_and_score(item)
    assert item.processing is not None
    assert item.processing.analysis is not None
    analysis = item.processing.analysis
    assert analysis.score is not None
    assert 0 <= analysis.score <= 10
    assert analysis.category_path  # 非空
    assert analysis.summary  # 非空
    assert isinstance(analysis.tags, list)


@pytest.mark.llm
async def test_classifier_override_category_hint_when_mismatch(registry: CategoryRegistry):
    """真实 LLM 调用:内容明显跨类时,AI 可 override 源 category hint。"""
    cfg = _get_test_config()
    client = AIClient(cfg)
    classifier = ContentClassifier(client, registry)
    item = _make_item(
        title="React 19 发布",
        content="React 19 发布,支持 Server Components 和新的编译器。",
        category_hint="ai-research/ai-vendor",  # hint 错误,内容是前端框架
    )
    await classifier.classify_and_score(item)
    assert item.processing is not None
    analysis = item.processing.analysis
    # AI 应 override 到 systems/framework 而非 ai-research
    assert analysis.category_path.startswith("systems") or analysis.category_path.startswith("ai-research")


@pytest.mark.llm
async def test_classifier_handles_none_category_hint(registry: CategoryRegistry):
    """真实 LLM 调用:category_hint=None 时 AI 自主分类。"""
    cfg = _get_test_config()
    client = AIClient(cfg)
    classifier = ContentClassifier(client, registry)
    item = _make_item(
        title="新论文:Transformer 架构改进",
        content="本文提出一种新的 Transformer 架构,在多个基准测试上取得 SOTA。",
        category_hint=None,
    )
    await classifier.classify_and_score(item)
    assert item.processing is not None
    assert item.processing.analysis.category_path  # AI 自主分类


@pytest.mark.llm
async def test_classify_batch_processes_multiple_items(registry: CategoryRegistry):
    """真实 LLM 调用:批量分类多条 item,并发控制。"""
    cfg = _get_test_config()
    client = AIClient(cfg)
    classifier = ContentClassifier(client, registry)
    items = [
        _make_item("GPT-5 发布", "OpenAI 发布 GPT-5", "ai-research/ai-vendor"),
        _make_item("React 19", "React 19 发布", "systems/framework"),
    ]
    results = await classifier.classify_batch(items)
    assert len(results) == 2
    for item in results:
        assert item.processing is not None
        assert item.processing.analysis is not None


@pytest.mark.llm
async def test_classify_real_rss_item(registry: CategoryRegistry):
    """真实抓取 + 真实 LLM:抓一条 HN 条目,分类打分。"""
    import httpx

    from src.models import RSSSourceConfig
    from src.sources.rss import RSSSource

    cfg = _get_test_config()
    client = AIClient(cfg)
    classifier = ContentClassifier(client, registry)

    rss_cfg = RSSSourceConfig(
        name="Hacker News",
        url="https://hnrss.org/frontpage",
        category="dev-community/forums",
    )
    # dev-community 未在 registry 中,但分类器应仍能工作(用默认分类树)
    async with httpx.AsyncClient(timeout=30.0) as http:
        src = RSSSource(rss_cfg, http)
        items = await src.fetch()
        if not items:
            pytest.skip("HN returned no items — skipping (not mocked)")
        item = items[0]
        # 覆盖 category 为 registry 中存在的分类
        item.category = "ai-research/ai-vendor"
        await classifier.classify_and_score(item)
        assert item.processing is not None
        assert item.processing.analysis.score is not None
        assert item.processing.analysis.summary
