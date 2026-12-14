"""总结落盘测试:Markdown 写入 data/summaries/YYYY-MM-DD.md,真实文件 I/O。"""
from datetime import UTC, datetime
from pathlib import Path

import pytest

from src.storage.summaries import SummaryStore


@pytest.fixture
def store(tmp_path: Path) -> SummaryStore:
    """临时 summaries 目录的 SummaryStore。"""
    return SummaryStore(tmp_path / "summaries")


def test_save_summary_creates_file(store: SummaryStore):
    """save 写入 Markdown 到 data/summaries/YYYY-MM-DD.md 并返回路径。"""
    date = datetime(2026, 9, 17, tzinfo=UTC)
    path = store.save(content="# 简报\n\n内容", date=date)
    assert path == store.summaries_dir / "2026-09-17.md"
    assert "# 简报" in path.read_text(encoding="utf-8")


def test_save_overwrites_existing(store: SummaryStore):
    """重复保存同一日期:覆盖旧内容。"""
    date = datetime(2026, 9, 17, tzinfo=UTC)
    store.save(content="旧内容", date=date)
    path = store.save(content="新内容", date=date)
    content = path.read_text(encoding="utf-8")
    assert content == "新内容"


def test_store_creates_dir_if_not_exists(tmp_path: Path):
    """目录不存在时自动创建。"""
    summaries_dir = tmp_path / "new" / "summaries"
    store = SummaryStore(summaries_dir)
    assert not summaries_dir.exists()
    date = datetime(2026, 9, 17, tzinfo=UTC)
    store.save(content="内容", date=date)
    assert summaries_dir.exists()
    assert (summaries_dir / "2026-09-17.md").exists()
