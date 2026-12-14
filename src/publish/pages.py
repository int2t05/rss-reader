"""GitHub Pages 发布:把每日简报写入 docs/_posts/YYYY-MM-DD-daily-briefing.md。

内容是纯 Markdown(无 front matter):站点由 src/publish/build_site.py 直接解析这些文件。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

# 文件名沿用 日期-slug 约定,固定 slug,日报无独立标题
_POST_SLUG = "daily-briefing"


class GitHubPagesPublisher:
    """简报归档写入器:按日期命名,同日重复发布覆盖旧内容。

    示例:
        publisher = GitHubPagesPublisher("docs/_posts")
        publisher.publish(content=md, date=datetime.now())
    """

    def __init__(self, posts_dir: Path | str):
        """指定 docs/_posts 目录,不存在时延迟创建(首次 publish 时建)。"""
        self.posts_dir = Path(posts_dir)

    def publish(self, content: str, date: datetime) -> Path:
        """发布简报到 docs/_posts/YYYY-MM-DD-daily-briefing.md,返回文件路径。"""
        self.posts_dir.mkdir(parents=True, exist_ok=True)
        path = self.posts_dir / f"{date.strftime('%Y-%m-%d')}-{_POST_SLUG}.md"
        path.write_text(content, encoding="utf-8")
        return path
