"""SQLite 去重状态测试:真实 SQLite 操作,无 mock。"""
from pathlib import Path

import pytest

from src.storage.dedup import DedupStore


@pytest.fixture
def store(tmp_path: Path) -> DedupStore:
    """临时 SQLite 文件的 DedupStore。"""
    return DedupStore(tmp_path / "dedup.db")


def test_new_items_are_unprocessed(store: DedupStore):
    """未处理过的 item_id 全部返回。"""
    assert store.batch_unprocessed(["a", "b"]) == ["a", "b"]


def test_mark_processed_then_excluded(store: DedupStore):
    """标记后不再出现在未处理列表里。"""
    store.mark_processed(["rss_test_abc"])
    assert store.batch_unprocessed(["rss_test_abc"]) == []


def test_mark_processed_idempotent(store: DedupStore):
    """重复标记幂等:多次 mark_processed 不报错,结果一致。"""
    store.mark_processed(["rss_test_abc"])
    store.mark_processed(["rss_test_abc"])
    assert store.batch_unprocessed(["rss_test_abc"]) == []


def test_persistence_across_reopen(tmp_path: Path):
    """DedupStore 重开后,已处理的 item_id 仍然存在。"""
    store1 = DedupStore(tmp_path / "dedup.db")
    store1.mark_processed(["rss_test_persist"])
    store1.close()

    store2 = DedupStore(tmp_path / "dedup.db")
    assert store2.batch_unprocessed(["rss_test_persist"]) == []
    store2.close()


def test_batch_unprocessed_keeps_input_order(store: DedupStore):
    """批量查询:返回未处理的 item_id,保持输入顺序。"""
    store.mark_processed(["a", "b"])
    assert store.batch_unprocessed(["d", "a", "c", "b"]) == ["d", "c"]


def test_empty_inputs_are_noops(store: DedupStore):
    """空列表不报错。"""
    store.mark_processed([])
    assert store.batch_unprocessed([]) == []


def test_context_manager(tmp_path: Path):
    """DedupStore 支持 with 语法,自动 close。"""
    with DedupStore(tmp_path / "dedup.db") as store:
        store.mark_processed(["x"])
        assert store.batch_unprocessed(["x", "y"]) == ["y"]
