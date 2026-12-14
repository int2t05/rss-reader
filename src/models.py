"""数据模型:配置、ContentItem 及其处理结果,贯穿两段式 pipeline。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class AIConfig(BaseModel):
    """LLM 客户端配置:api_key_env 只存环境变量名,绝不存 key 本身。"""

    model: str = "gpt-4o-mini"
    api_key_env: str = "OPENAI_API_KEY"
    base_url: str | None = None
    analysis_concurrency: int = 5


class FreshnessConfig(BaseModel):
    """时效设置:Tier2 硬截止天数,超过即丢弃。"""

    max_age_days: int = 7


class QueueConfig(BaseModel):
    """队列消费设置:每源每轮最多消费多少条未处理条目。"""

    max_per_source: int = 30


class DigestConfig(BaseModel):
    """每日阅读预算:总量、单一来源上限与必读条数,决定简报最终篇幅。"""

    daily_limit: int = 20
    max_per_source: int = 2
    must_read: int = 3


class OutputsConfig(BaseModel):
    """发布渠道:GitHub Pages 与 webhook 列表。"""

    github_pages: bool = False
    webhook: list[dict[str, Any]] = Field(default_factory=list)


class RSSSourceConfig(BaseModel):
    """RSS 源配置:feeds/*.yml 中单条源的映射。

    示例:
        cfg = RSSSourceConfig(name="Anthropic", url="https://...", category="ai-research/ai-vendor")
    """

    name: str
    url: str
    category: str
    enabled: bool = True


class CategoryConfig(BaseModel):
    """分类配置:分类树的顶层节点,驱动 Tier2 阈值过滤与配额。"""

    name: str
    enabled: bool
    display_name: str  # 中文显示名
    threshold: float
    digest_limit: int
    children: list[str] = Field(default_factory=list)


class Config(BaseModel):
    """运行时配置聚合:AI、分类树、源列表、队列、阅读预算、输出渠道。"""

    ai: AIConfig
    categories: dict[str, dict[str, Any]]  # 原始分类段,交给 CategoryRegistry 解析
    sources: list[RSSSourceConfig]  # 仅启用源
    outputs: OutputsConfig
    rsshub_base_url: str | None
    data_dir: Path
    freshness: FreshnessConfig
    queue: QueueConfig
    digest: DigestConfig


class ContentAnalysis(BaseModel):
    """Tier1 输出:分类路径 + 分数 + 摘要 + 标签。

    failed=True 表示 LLM 调用或解析失败(分数与摘要不可信),
    编排层据此不推进消费位点,留待下次运行重试。
    """

    category_path: str
    score: float
    summary: str
    tags: list[str] = Field(default_factory=list)
    failed: bool = False


class ItemProcessing(BaseModel):
    """单条 ContentItem 的处理中间态:Tier1 分析结果。"""

    analysis: ContentAnalysis | None = None


class ContentItem(BaseModel):
    """信息条目:Source 层产出,两段式 pipeline 的核心载体。

    category 字段为源级 category hint(如 "ai-research/ai-vendor"),
    Tier1 可 override,默认沿用。
    """

    id: str
    title: str
    url: str
    content: str
    author: str
    published_at: datetime
    category: str | None = None
    metadata: dict = Field(default_factory=dict)
    processing: ItemProcessing | None = None

    @property
    def source(self) -> str:
        """来源标识:源名;缺失时退回条目 ID(视为独立来源,不受单一来源上限约束)。"""
        return self.metadata.get("feed_name") or self.id

    @property
    def source_label(self) -> str:
        """来源显示名:X 帖子附带 @账号,其余只有源名。"""
        name = self.metadata.get("feed_name") or "Unknown"
        handle = self.metadata.get("handle")
        return f"{name} (@{handle})" if handle else name
