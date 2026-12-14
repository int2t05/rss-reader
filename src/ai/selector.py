"""ContentSelector:Tier2 选取器,纯程序逻辑(URL 去重 + 时效硬截止 + 阈值过滤 + 阅读预算)+ 可选主题去重。

流程:
1. 跨源 URL 去重(规范化 URL 合并,保留高分)
2. 时效硬截止(超过 max_age_days 的陈旧条目直接丢弃)
3. 分类感知阈值过滤(每分类独立 threshold)
4. 主题去重(可选,按父分类分组,LLM 判断同事件)
5. 阅读预算:单一来源上限 → 分类配额 → 每日总量(按分类内名次轮转裁剪)
"""

from __future__ import annotations

import asyncio
import logging
from collections import Counter
from datetime import UTC, datetime

from src.ai.client import AIClient
from src.ai.prompting.deduplication import (
    topic_dedup_system_prompt,
    topic_dedup_user_prompt,
)
from src.ai.utils import parse_json_array_response
from src.models import ContentItem
from src.processing.categories import CategoryRegistry
from src.processing.dedup import dedup_by_url, group_by_category, item_score

logger = logging.getLogger(__name__)

# 主题去重每批上限:控制单次 LLM prompt 大小与时延,大组(如 arXiv)分批并发处理
_TOPIC_DEDUP_CHUNK = 30


def _item_brief(item: ContentItem) -> str:
    """条目单行摘要:标题 + 摘要前 60 字(无分析时为空),供去重 prompt 使用。"""
    analysis = item.processing.analysis if item.processing else None
    return f"{item.title} {(analysis.summary if analysis else '')[:60]}"


def pick_must_read(items: list[ContentItem], count: int) -> list[ContentItem]:
    """挑今日必读:按分数降序,每个来源至多一条。"""
    picked: list[ContentItem] = []
    seen: set[str] = set()
    for item in sorted(items, key=item_score, reverse=True):
        if len(picked) == count:
            break
        if item.source in seen:
            continue
        seen.add(item.source)
        picked.append(item)
    return picked


class ContentSelector:
    """Tier2 选取器:URL 去重 → 时效硬截止 → 阈值过滤 → 主题去重 → 阅读预算。

    示例:
        selector = ContentSelector(registry, client=ai_client, daily_limit=20, max_per_source=2)
        selected = await selector.select(items)
        # selected 不超过 daily_limit 条,按分数降序
    """

    def __init__(
        self,
        categories: CategoryRegistry,
        client: AIClient | None = None,
        *,
        max_age_days: int = 7,
        daily_limit: int = 20,
        max_per_source: int = 2,
    ):
        """指定分类注册表与 AI 客户端(主题去重时必需,纯逻辑步骤可传 None)。

        max_age_days 为时效硬截止天数;daily_limit 为每日总量;max_per_source 为单一来源上限。
        """
        self.categories = categories
        self.client = client
        self.max_age_days = max_age_days
        self.daily_limit = daily_limit
        self.max_per_source = max_per_source

    async def select(
        self,
        items: list[ContentItem],
        use_llm_dedup: bool = True,
        now: datetime | None = None,
    ) -> list[ContentItem]:
        """选取流程:URL 去重 → 时效硬截止 → 阈值过滤 → 主题去重(可选)→ 阅读预算。

        now 为时效基准(回填模式传回填日期),默认当前 UTC 时间。
        use_llm_dedup=False 时跳过 LLM 主题去重,仅纯程序逻辑(用于测试/低成本场景)。
        """
        now = now or datetime.now(UTC)

        # 1. 跨源 URL 去重
        before = len(items)
        items = dedup_by_url(items)
        logger.info("Tier2 URL 去重:%d → %d", before, len(items))

        # 2. 时效硬截止
        before = len(items)
        items = self._filter_by_age(items, now)
        logger.info("Tier2 时效过滤(>%d 天):%d → %d", self.max_age_days, before, len(items))

        # 3. 分类感知阈值过滤
        before = len(items)
        items = self._filter_by_threshold(items)
        logger.info("Tier2 阈值过滤:%d → %d", before, len(items))

        # 4. 主题去重(可选,需 LLM)
        if use_llm_dedup and self.client is not None and len(items) > 1:
            before = len(items)
            items = await self._topic_dedup(items)
            logger.info("Tier2 主题去重:%d → %d", before, len(items))

        # 5. 阅读预算
        items = self._apply_quota(items)
        logger.info("Tier2 阅读预算后:%d 条(上限 %d)", len(items), self.daily_limit)
        return items

    def _filter_by_age(self, items: list[ContentItem], now: datetime) -> list[ContentItem]:
        """时效硬截止:距今超过 max_age_days 的陈旧条目直接丢弃,保证「今日」简报不含旧闻。"""
        return [it for it in items if max((now - it.published_at).days, 0) <= self.max_age_days]

    def _filter_by_threshold(self, items: list[ContentItem]) -> list[ContentItem]:
        """分类感知阈值过滤:每分类独立 threshold,低于阈值的丢弃。

        未知分类(不在 registry)的条目也被丢弃。
        """
        result: list[ContentItem] = []
        for item in items:
            if not item.processing or not item.processing.analysis:
                continue
            path = item.processing.analysis.category_path
            cat = self.categories.get_by_path(path)
            if cat is None:
                logger.debug("Dropping item %s: unknown category %s", item.id, path)
                continue
            if item.processing.analysis.score >= cat.threshold:
                result.append(item)
        return result

    async def _topic_dedup(self, items: list[ContentItem]) -> list[ContentItem]:
        """主题去重:按父分类分组,大组分批并发 LLM 聚类,每簇保留分数最高的。

        大组(如 arXiv 200+ 条)按 _TOPIC_DEDUP_CHUNK 分批,每批一次 LLM 调用,
        prompt 大小有界,批次间 asyncio.gather 并发,避免单次巨大 prompt 拖死。
        """
        grouped = group_by_category(items)
        # 单元素组直通,多元素组按 chunk 切批
        result: list[ContentItem] = []
        batches: list[tuple[str, list[ContentItem]]] = []
        for parent_cat, cat_items in grouped.items():
            if len(cat_items) <= 1:
                result.extend(cat_items)
                continue
            for i in range(0, len(cat_items), _TOPIC_DEDUP_CHUNK):
                batches.append((parent_cat, cat_items[i : i + _TOPIC_DEDUP_CHUNK]))

        # 并发聚类:每批一次 LLM 调用
        clusters_list = await asyncio.gather(
            *(self._cluster_by_topic(cat, chunk) for cat, chunk in batches)
        )

        # 每簇保留分数最高
        for clusters in clusters_list:
            for cluster in clusters:
                if cluster:
                    result.append(max(cluster, key=item_score))

        return result

    async def _cluster_by_topic(
        self, parent_cat: str, items: list[ContentItem]
    ) -> list[list[ContentItem]]:
        """让 LLM 判断同组内哪些条目是同一事件,返回聚类。"""
        items_summary = "\n".join(f"{i + 1}. [ID: {it.id}] {_item_brief(it)}" for i, it in enumerate(items))

        system_prompt = topic_dedup_system_prompt()
        user_prompt = topic_dedup_user_prompt(category=parent_cat, items_summary=items_summary)

        # LLM 调用已由 tenacity 重试 3 次,此处兜底:耗尽重试后保留全部条目,不崩管线
        try:
            response = await self.client.complete(system=system_prompt, user=user_prompt)
        except Exception as e:
            logger.warning("Topic dedup LLM call failed for %s, keeping all items: %s", parent_cat, e)
            return [[item] for item in items]

        clusters_raw = parse_json_array_response(response)
        if clusters_raw is None:
            logger.warning("Topic dedup parse failed for %s, keeping all items", parent_cat)
            return [[item] for item in items]

        # 映射 ID → item
        id_to_item = {it.id: it for it in items}
        clusters: list[list[ContentItem]] = []
        seen_ids: set[str] = set()
        for group in clusters_raw:
            if not isinstance(group, list):
                continue
            cluster_items = [id_to_item[iid] for iid in group if iid in id_to_item and iid not in seen_ids]
            if cluster_items:
                clusters.append(cluster_items)
                seen_ids.update(it.id for it in cluster_items)

        # 未被任何簇包含的条目,各自成簇
        for it in items:
            if it.id not in seen_ids:
                clusters.append([it])

        return clusters

    def _apply_quota(self, items: list[ContentItem]) -> list[ContentItem]:
        """阅读预算:单一来源上限 → 分类配额 → 每日总量,最终按分数降序。

        每日总量按分类内名次轮转裁剪(各分类第 1 名先入选,再第 2 名…),
        保证每个分类的头条不被其他分类的次要条目挤掉。
        """
        grouped = group_by_category(items)
        ranked: dict[str, list[ContentItem]] = {}
        for cat in self.categories.all():  # 配置顺序即轮转顺序
            kept = self._take_within_category(grouped.get(cat.name, []), cat.digest_limit)
            if kept:
                ranked[cat.name] = kept

        selected: list[ContentItem] = []
        for rank in range(max((len(v) for v in ranked.values()), default=0)):
            for cat_items in ranked.values():
                if rank < len(cat_items) and len(selected) < self.daily_limit:
                    selected.append(cat_items[rank])
        selected.sort(key=item_score, reverse=True)
        return selected

    def _take_within_category(self, items: list[ContentItem], limit: int) -> list[ContentItem]:
        """分类内按分数降序取前 limit 条,同一来源最多 max_per_source 条。"""
        kept: list[ContentItem] = []
        per_source: Counter[str] = Counter()
        for item in sorted(items, key=item_score, reverse=True):
            if len(kept) == limit:
                break
            if per_source[item.source] >= self.max_per_source:
                continue
            per_source[item.source] += 1
            kept.append(item)
        return kept
