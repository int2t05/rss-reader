"""总结落盘:Markdown 写入 data/summaries/YYYY-MM-DD.md(本地产物,目录不存在时自动创建)。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path


class SummaryStore:
    """Markdown 总结存储:落盘到 data/summaries/ 目录,可 diff,可 git。

    示例:
        store = SummaryStore("data/summaries")
        store.save(content=md, date=datetime.now())
    """

    def __init__(self, summaries_dir: Path | str):
        """指定 summaries 目录,不存在时延迟创建(首次 save 时建)。"""
        self.summaries_dir = Path(summaries_dir)

    def save(self, content: str, date: datetime) -> Path:
        """写入总结到 data/summaries/YYYY-MM-DD.md,返回文件路径。"""
        self.summaries_dir.mkdir(parents=True, exist_ok=True)
        path = self.summaries_dir / f"{date.strftime('%Y-%m-%d')}.md"
        path.write_text(content, encoding="utf-8")
        return path
