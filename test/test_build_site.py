"""纯静态站点生成器测试：解析、转义与产物输出。"""

from pathlib import Path

from src.publish.build_site import build_site, parse_briefing_post

SAMPLE_POST = """---
layout: post
title: "每日简报 · 2026-11-23"
---

# 每日简报 · 2026-11-23

**本期精选**：1 条

## AI 研究 {#ai-research}

### [<script>alert(1)</script> 新模型发布](https://example.com/news)

*发布于 11月23日*
"""


def test_parse_and_build_site(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    posts = docs / "_posts"
    posts.mkdir(parents=True)
    md = posts / "2026-11-23-daily-briefing.md"
    md.write_text(SAMPLE_POST, encoding="utf-8")

    post = parse_briefing_post(md)
    assert post.day == "2026-11-23"
    assert post.item_count == 1
    assert post.sections[0].slug == "ai-research"

    dist = build_site(docs)
    index_html = (dist / "index.html").read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in index_html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in index_html
    assert (dist / "posts" / "2026" / "11" / "23" / "daily-briefing" / "index.html").exists()
    assert (dist / "calendar.html").exists()
    assert (dist / "assets" / "tokens.css").exists()
