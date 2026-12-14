"""纯静态站点生成器测试：新版/旧版简报解析、转义与产物输出。"""

import hashlib
from pathlib import Path

from src.publish.build_site import build_site, parse_briefing_post
from src.utils.url import normalize_url

NEW_POST = r"""# 每日简报 · 2026-12-14

**本期精选**：4 条

## 今日必读 {#must-read}

### [研究相关：某团队提出 LOR 框架 \[含括号\]](https://arxiv.org/abs/2612.00001)

*分类 论文科研 · 来源 arXiv cs.AI · 发布于 12月14日*

### [Anthropic 表示新模型稳定性提升。](https://x.com/AnthropicAI/status/123)

*分类 X 动态 · 来源 Anthropic \(@AnthropicAI\) · 发布于 12月14日*

## AI 研究 {#ai-research}

### [OpenAI 发布 GPT-6.3 Astra。](https://openai.com/news/astra?utm_source=rss)

*来源 OpenAI Blog · 发布于 12月14日*

## X 动态 {#x}

### [Karpathy 称上下文窗口是新的内存。](https://x.com/karpathy/status/456)

*来源 Andrej Karpathy \(@karpathy\) · 发布于 12月13日*
"""

LEGACY_POST = """---
layout: post
title: "每日简报 · 2026-09-18"
---

# 每日简报 · 2026-09-18

**统计**: 2 条目

## ai-research

### [An expert-level generalist AI for abdominal CT diagnosis](https://www.science.org/doi/abs/10.1126/science.aec6129)

- **分数**: 9.0
- **摘要**: Science 期刊发表腹部 CT 诊断专家级通用 AI
- **标签: 医学AI, CT影像**

### [<script>alert(1)</script> 新模型发布](https://example.com/news)

*发布于 9月18日*
"""


def _write_post(posts: Path, name: str, text: str) -> Path:
    posts.mkdir(parents=True, exist_ok=True)
    path = posts / name
    path.write_text(text, encoding="utf-8")
    return path


def test_parse_new_post_sections_and_count(tmp_path: Path) -> None:
    """新版简报：分节顺序、条数与非旧版标记。"""
    post = parse_briefing_post(_write_post(tmp_path, "2026-12-14-daily-briefing.md", NEW_POST))
    assert post.day == "2026-12-14"
    assert post.item_count == 4
    assert [sec.slug for sec in post.sections] == ["must-read", "ai-research", "x"]
    assert post.legacy is False
    assert post.must_read_count == 2
    assert post.research_count == 1


def test_parse_new_post_item_fields(tmp_path: Path) -> None:
    """新版条目：分类/来源/@账号/研究相关标记，标题还原转义并去掉研究前缀。"""
    post = parse_briefing_post(_write_post(tmp_path, "2026-12-14-daily-briefing.md", NEW_POST))
    paper, anthropic = post.sections[0].items
    assert paper.title == "某团队提出 LOR 框架 [含括号]"
    assert paper.research is True
    assert paper.category == "论文科研"
    assert paper.source == "arXiv cs.AI"
    assert paper.published == "发布于 12月14日"
    assert paper.host == "arxiv.org"

    assert anthropic.source == "Anthropic"
    assert anthropic.handle == "AnthropicAI"
    assert anthropic.category == "X 动态"
    assert anthropic.host == "x.com"
    assert anthropic.research is False


def test_item_id_is_stable_url_hash(tmp_path: Path) -> None:
    """新版条目 ID 取规范化 URL 的哈希：去掉追踪参数后 ID 不变。"""
    post = parse_briefing_post(_write_post(tmp_path, "2026-12-14-daily-briefing.md", NEW_POST))
    item = post.sections[1].items[0]
    expected = hashlib.sha1(normalize_url("https://openai.com/news/astra").encode("utf-8")).hexdigest()[:12]
    assert item.item_id == expected


def test_build_new_post_outputs(tmp_path: Path) -> None:
    """构建产物：必读节与筛选按钮、X 账号标记、归档与日历页。"""
    docs = tmp_path / "docs"
    _write_post(docs / "_posts", "2026-12-14-daily-briefing.md", NEW_POST)

    dist = build_site(docs)
    index_html = (dist / "index.html").read_text(encoding="utf-8")
    assert 'id="must-read"' in index_html
    assert "category-section--must" in index_html
    assert 'data-filter="must"' in index_html
    assert 'data-filter="research"' in index_html
    assert 'data-filter="unread"' in index_html
    assert '<span class="x-mark" aria-hidden="true">X</span>@AnthropicAI' in index_html
    assert "研究相关" in index_html
    assert "某团队提出 LOR 框架 [含括号]" in index_html  # 转义已还原,输出时再转义为纯文本
    assert "本期精选 4 条" in index_html
    assert (dist / "posts" / "2026" / "12" / "14" / "daily-briefing" / "index.html").exists()
    assert (dist / "calendar.html").exists()
    assert (dist / "assets" / "tokens.css").exists()
    assert (dist / "assets" / "app.js").exists()


def test_build_escapes_untrusted_markup(tmp_path: Path) -> None:
    """标题里的 HTML 脚本被转义,不进入产物。"""
    docs = tmp_path / "docs"
    _write_post(docs / "_posts", "2026-09-18-daily-briefing.md", LEGACY_POST)

    dist = build_site(docs)
    index_html = (dist / "index.html").read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in index_html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in index_html


def test_parse_legacy_post_keeps_old_ids_and_summary(tmp_path: Path) -> None:
    """旧版简报：沿用「日期-序号」ID,摘要取自摘要行,分数与标签行被忽略。"""
    post = parse_briefing_post(_write_post(tmp_path, "2026-09-18-daily-briefing.md", LEGACY_POST))
    assert post.legacy is True
    assert post.item_count == 2
    first, second = post.sections[0].items
    assert first.item_id == "2026-09-18-1"
    assert second.item_id == "2026-09-18-2"
    assert first.summary == "Science 期刊发表腹部 CT 诊断专家级通用 AI"
    assert "分数" not in first.summary
    assert second.published == "发布于 9月18日"
    assert second.source == ""


def test_build_legacy_post_hides_score_and_tag_lines(tmp_path: Path) -> None:
    """旧版简报的分数/标签不进入阅读面,也不显示新版筛选按钮。"""
    docs = tmp_path / "docs"
    _write_post(docs / "_posts", "2026-09-18-daily-briefing.md", LEGACY_POST)

    index_html = (build_site(docs) / "index.html").read_text(encoding="utf-8")
    assert "分数" not in index_html
    assert "9.0<" not in index_html
    assert "医学AI" not in index_html
    assert 'data-filter="must"' not in index_html
    assert 'data-filter="unread"' in index_html


def test_build_empty_post_shows_empty_state(tmp_path: Path) -> None:
    """没有精选条目的简报:显示空状态,不显示筛选栏。"""
    docs = tmp_path / "docs"
    _write_post(docs / "_posts", "2026-12-15-daily-briefing.md", "# 每日简报 · 2026-12-15\n\n今天没有精选内容。\n")

    index_html = (build_site(docs) / "index.html").read_text(encoding="utf-8")
    assert "今天没有精选内容" in index_html
    assert "data-brief-search" not in index_html


def test_calendar_marks_days_with_item_counts(tmp_path: Path) -> None:
    """日历页的每天 chip 带日期与条数,供前端判断整期是否已读。"""
    docs = tmp_path / "docs"
    _write_post(docs / "_posts", "2026-12-14-daily-briefing.md", NEW_POST)

    calendar_html = (build_site(docs) / "calendar.html").read_text(encoding="utf-8")
    assert 'data-day="2026-12-14"' in calendar_html
    assert 'data-count="4"' in calendar_html
    assert "2026-12" in calendar_html
