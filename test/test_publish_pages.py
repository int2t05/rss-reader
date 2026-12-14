"""简报归档写入测试:docs/_posts/YYYY-MM-DD-daily-briefing.md 为纯 Markdown。

真实文件 I/O,无网络无 LLM。
"""
from datetime import UTC, datetime
from pathlib import Path

import pytest

from src.publish.pages import GitHubPagesPublisher


@pytest.fixture
def publisher(tmp_path: Path) -> GitHubPagesPublisher:
    """临时 docs/_posts 目录的 Publisher。"""
    return GitHubPagesPublisher(posts_dir=tmp_path / "docs" / "_posts")


def test_publisher_publish_creates_file(publisher: GitHubPagesPublisher):
    """发布简报:创建 YYYY-MM-DD-daily-briefing.md,内容原样写入。"""
    date = datetime(2026, 9, 17, tzinfo=UTC)
    path = publisher.publish(content="# 中文简报\n\n正文\n", date=date)
    assert path.exists()
    assert path.name == "2026-09-17-daily-briefing.md"
    assert path.read_text(encoding="utf-8") == "# 中文简报\n\n正文\n"


def test_publisher_writes_plain_markdown_without_front_matter(publisher: GitHubPagesPublisher):
    """新简报不再带 Jekyll/Chirpy front matter。"""
    date = datetime(2026, 9, 17, tzinfo=UTC)
    path = publisher.publish(content="# 每日简报 · 2026-09-17", date=date)
    content = path.read_text(encoding="utf-8")
    assert not content.startswith("---")
    assert "layout: post" not in content


def test_publisher_creates_dir_if_not_exists(tmp_path: Path):
    """docs/_posts 不存在时自动创建。"""
    posts_dir = tmp_path / "new" / "docs" / "_posts"
    publisher = GitHubPagesPublisher(posts_dir=posts_dir)
    assert not posts_dir.exists()
    date = datetime(2026, 9, 17, tzinfo=UTC)
    publisher.publish(content="# 简报", date=date)
    assert posts_dir.exists()
    assert (posts_dir / "2026-09-17-daily-briefing.md").exists()


def test_publisher_overwrites_existing(publisher: GitHubPagesPublisher):
    """重复发布同一日期:覆盖旧内容。"""
    date = datetime(2026, 9, 17, tzinfo=UTC)
    publisher.publish(content="# 旧简报", date=date)
    publisher.publish(content="# 新简报", date=date)
    file_content = (publisher.posts_dir / "2026-09-17-daily-briefing.md").read_text(encoding="utf-8")
    assert "新简报" in file_content
    assert "旧简报" not in file_content
