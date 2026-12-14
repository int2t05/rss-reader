"""Tier1 分类+打分 prompt 构建测试:system + user prompt 模板。

纯逻辑测试,验证 prompt 结构与变量注入(含时效规则与发布时间)。
"""
from datetime import UTC, datetime

import pytest

from src.ai.prompting.classification import (
    analysis_system_prompt,
    analysis_user_prompt,
)


@pytest.fixture
def category_tree_json() -> str:
    """模拟 CategoryRegistry.category_tree_json() 输出。"""
    return (
        '{\n'
        '  "ai-research": {"display_name": "AI 研究", "threshold": 7.0, '
        '"children": ["ai-vendor", "ai-researcher", "ai-papers"]},\n'
        '  "systems": {"display_name": "系统工程", "threshold": 5.0, "children": ["eng-blog", "framework"]}\n'
        '}'
    )


def test_system_prompt_contains_category_tree(category_tree_json: str):
    """system prompt 注入分类树 JSON。"""
    prompt = analysis_system_prompt(category_tree_json)
    assert "ai-research" in prompt
    assert "ai-vendor" in prompt
    assert "systems" in prompt


def test_system_prompt_instructs_json_output(category_tree_json: str):
    """system prompt 要求输出 JSON 对象。"""
    prompt = analysis_system_prompt(category_tree_json)
    assert "JSON" in prompt or "json" in prompt
    assert "category" in prompt
    assert "score" in prompt
    assert "summary" in prompt
    assert "tags" in prompt


def test_system_prompt_requires_a_concise_chinese_news_sentence(category_tree_json: str):
    """summary 同时作为链接名与目录标题,要求简体中文短句。"""
    prompt = analysis_system_prompt(category_tree_json)
    assert "也会用作原文链接名称和目录标题" in prompt
    assert "20–45 个汉字" in prompt
    assert "不要整句照抄英文标题" in prompt
    assert "不复述打分、热度或标签" in prompt
    assert "用简体中文标点" in prompt
    assert "研究相关：" in prompt


def test_system_prompt_specifies_score_range(category_tree_json: str):
    """system prompt 说明 0-10 评分标准。"""
    prompt = analysis_system_prompt(category_tree_json)
    assert "0" in prompt and "10" in prompt


def test_system_prompt_penalizes_low_information_posts(category_tree_json: str):
    """无信息量的短帖(表情、寒暄、玩梗)给低分,避免噪声进入简报。"""
    prompt = analysis_system_prompt(category_tree_json)
    assert "短帖" in prompt
    assert "0-3 分" in prompt


def test_system_prompt_guides_x_posts(category_tree_json: str):
    """X 帖子按「谁发了什么」写,个人观点用引述,不写成事实。"""
    prompt = analysis_system_prompt(category_tree_json)
    assert "X 帖子" in prompt
    assert "引述" in prompt


def test_system_prompt_keeps_term_and_plain_text_rules(category_tree_json: str):
    """术语准确与纯文本输出两条规则保留在 prompt 里。"""
    prompt = analysis_system_prompt(category_tree_json)
    assert "事件名称用准确术语" in prompt
    assert "保持纯文本" in prompt


def test_system_prompt_includes_category_hint_rule(category_tree_json: str):
    """system prompt 说明源 category hint 可 override 规则。"""
    prompt = analysis_system_prompt(category_tree_json)
    assert "override" in prompt.lower() or "hint" in prompt.lower() or "源" in prompt


def test_system_prompt_includes_freshness_rule(category_tree_json: str):
    """system prompt 含时效降分规则与研究相关豁免。"""
    prompt = analysis_system_prompt(category_tree_json)
    assert "时效性" in prompt
    assert "距今" in prompt
    assert "豁免" in prompt


def test_user_prompt_contains_title():
    """user prompt 包含条目标题。"""
    prompt = analysis_user_prompt(
        title="GPT-5 发布",
        content="OpenAI 发布 GPT-5,支持多模态推理",
        feed_name="OpenAI News",
        category_hint="ai-research/ai-vendor",
        published_at=datetime(2026, 10, 16, tzinfo=UTC),
        now=datetime(2026, 10, 16, tzinfo=UTC),
    )
    assert "GPT-5 发布" in prompt


def test_user_prompt_contains_content():
    """user prompt 包含条目内容(截取)。"""
    long_content = "技术细节" * 200
    prompt = analysis_user_prompt(
        title="测试",
        content=long_content,
        feed_name="Feed",
        category_hint="ai-research/ai-papers",
        published_at=datetime(2026, 10, 16, tzinfo=UTC),
        now=datetime(2026, 10, 16, tzinfo=UTC),
        max_chars=500,
    )
    assert "技术细节" in prompt
    assert len(prompt) < len(long_content) * 2  # 内容被截取


def test_user_prompt_contains_category_hint():
    """user prompt 包含源级 category hint。"""
    prompt = analysis_user_prompt(
        title="测试",
        content="内容",
        feed_name="Anthropic",
        category_hint="ai-research/ai-vendor",
        published_at=datetime(2026, 10, 16, tzinfo=UTC),
        now=datetime(2026, 10, 16, tzinfo=UTC),
    )
    assert "ai-research/ai-vendor" in prompt
    assert "Anthropic" in prompt


def test_user_prompt_handles_none_category_hint():
    """category_hint=None 时 prompt 正常生成,提示 AI 自主分类。"""
    prompt = analysis_user_prompt(
        title="测试",
        content="内容",
        feed_name="Unknown",
        category_hint=None,
        published_at=datetime(2026, 10, 16, tzinfo=UTC),
        now=datetime(2026, 10, 16, tzinfo=UTC),
    )
    assert "测试" in prompt
    assert "Unknown" in prompt


def test_user_prompt_handles_empty_content():
    """空内容时 prompt 正常生成。"""
    prompt = analysis_user_prompt(
        title="空内容",
        content="",
        feed_name="Feed",
        category_hint=None,
        published_at=datetime(2026, 10, 16, tzinfo=UTC),
        now=datetime(2026, 10, 16, tzinfo=UTC),
    )
    assert "空内容" in prompt


def test_user_prompt_contains_published_date_and_age():
    """user prompt 含发布日期与距今天数,供时效打分。"""
    prompt = analysis_user_prompt(
        title="测试",
        content="内容",
        feed_name="Feed",
        category_hint=None,
        published_at=datetime(2026, 10, 13, tzinfo=UTC),
        now=datetime(2026, 10, 16, tzinfo=UTC),
    )
    assert "2026-10-13" in prompt
    assert "距今 3 天" in prompt


def test_user_prompt_future_date_clamps_age_to_zero():
    """发布时间在未来(异常 feed)时距今天数钳制为 0,不出现负数。"""
    prompt = analysis_user_prompt(
        title="测试",
        content="内容",
        feed_name="Feed",
        category_hint=None,
        published_at=datetime(2026, 10, 20, tzinfo=UTC),
        now=datetime(2026, 10, 16, tzinfo=UTC),
    )
    assert "距今 0 天" in prompt
