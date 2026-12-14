"""SQLite 去重状态:记录已处理的 item_id + fetched_at,作为 RSS 队列的消费位点。"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path


class DedupStore:
    """SQLite 去重存储:item_id → fetched_at。

    示例:
        store = DedupStore("data/dedup.db")
        fresh = store.batch_unprocessed([item.id for item in items])
        store.mark_processed(fresh)
    """

    def __init__(self, db_path: Path | str):
        """打开 SQLite 文件,自动建表。WAL 模式提升并发写,check_same_thread=False 适配 async。"""
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS processed_items (
                item_id TEXT PRIMARY KEY,
                fetched_at TEXT NOT NULL
            )
            """
        )
        self._conn.commit()

    def batch_unprocessed(self, item_ids: list[str]) -> list[str]:
        """批量查询:返回未处理的 item_id 列表,保持输入顺序。"""
        if not item_ids:
            return []
        placeholders = ",".join("?" * len(item_ids))
        cur = self._conn.execute(
            f"SELECT item_id FROM processed_items WHERE item_id IN ({placeholders})",
            item_ids,
        )
        processed = {row[0] for row in cur.fetchall()}
        return [iid for iid in item_ids if iid not in processed]

    def mark_processed(self, item_ids: list[str]) -> None:
        """批量标记 item_id 为已处理(INSERT OR IGNORE,幂等,单事务提交)。"""
        if not item_ids:
            return
        now = datetime.now(UTC).isoformat()
        self._conn.executemany(
            "INSERT OR IGNORE INTO processed_items (item_id, fetched_at) VALUES (?, ?)",
            [(iid, now) for iid in item_ids],
        )
        self._conn.commit()

    def close(self) -> None:
        """关闭数据库连接。"""
        self._conn.close()

    def __enter__(self) -> DedupStore:
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()
