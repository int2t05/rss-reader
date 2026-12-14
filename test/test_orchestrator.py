"""编排层测试:消费位点推进规则与配置自检输出(真实文件,无网络无 LLM)。"""
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from src.models import ContentAnalysis, ContentItem, ItemProcessing
from src.orchestrator import _mark_processed, run_check_config
from src.storage.dedup import DedupStore


def _item(item_id: str, failed: bool = False, analyzed: bool = True) -> ContentItem:
    """构造测试条目:analyzed=False 表示没有 Tier1 分析结果。"""
    return ContentItem(
        id=item_id,
        title="标题",
        url=f"https://example.com/{item_id}",
        content="内容",
        author="作者",
        published_at=datetime(2026, 12, 14, tzinfo=UTC),
        processing=ItemProcessing(
            analysis=ContentAnalysis(category_path="systems/eng-blog", score=6.0, summary="摘要", failed=failed)
        )
        if analyzed
        else None,
    )


def test_mark_processed_skips_failed_and_unanalyzed(tmp_path: Path):
    """只有 Tier1 成功的条目推进消费位点,失败与未分析的条目下次运行重试。"""
    items = [_item("ok-1"), _item("bad-1", failed=True), _item("ok-2"), _item("none-1", analyzed=False)]
    _mark_processed(tmp_path, items)

    with DedupStore(tmp_path / "data" / "dedup.db") as store:
        unprocessed = store.batch_unprocessed(["ok-1", "bad-1", "ok-2", "none-1"])
    assert unprocessed == ["bad-1", "none-1"]


def test_mark_processed_with_no_successful_items(tmp_path: Path):
    """全部失败时不创建消费记录。"""
    _mark_processed(tmp_path, [_item("bad-1", failed=True)])
    assert not (tmp_path / "data" / "dedup.db").exists()


def test_run_check_config_prints_digest_budget(tmp_path: Path, capsys: pytest.CaptureFixture):
    """--check-config 输出分类、源数量与阅读预算。"""
    (tmp_path / "data").mkdir()
    (tmp_path / "feeds").mkdir()
    (tmp_path / "data" / "config.json").write_text(
        json.dumps(
            {
                "ai": {"model": "gpt-4o-mini"},
                "digest": {"daily_limit": 12, "max_per_source": 1, "must_read": 2},
                "categories": {
                    "ai-research": {"enabled": True, "display_name": "AI 研究", "threshold": 7.0, "digest_limit": 5},
                    "x": {"enabled": True, "display_name": "X 动态", "threshold": 6.0, "digest_limit": 4},
                },
                "outputs": {"github_pages": True},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (tmp_path / "feeds" / "x.yml").write_text(
        "- name: OpenAI\n  url: https://fixupx.com/OpenAI/feed.xml\n  category: x/labs\n",
        encoding="utf-8",
    )

    assert run_check_config(tmp_path) == 0
    out = capsys.readouterr().out
    assert "ai-research" in out
    assert "x" in out
    assert "每日 12 条" in out
    assert "分类上限合计 9" in out
    assert "1 enabled" in out


def test_run_check_config_missing_config(tmp_path: Path, capsys: pytest.CaptureFixture):
    """--check-config 无 config.json 时返回非零。"""
    assert run_check_config(tmp_path) != 0
