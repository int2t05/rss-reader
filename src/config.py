"""配置加载:JSON 主配置 + YAML 源配置,支持 ${VAR} 展开。

分类树只在 data/config.json 的 categories 段维护一份,不再有 categories/ 目录覆盖。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import yaml

from src.models import AIConfig, Config, DigestConfig, FreshnessConfig, OutputsConfig, QueueConfig, RSSSourceConfig
from src.utils.env import expand_env

logger = logging.getLogger(__name__)


def _load_feeds(feeds_root: Path) -> list[RSSSourceConfig]:
    """遍历 feeds/*.yml,合并为 RSSSourceConfig 列表,过滤 enabled=False,展开 ${VAR}。"""
    sources: list[RSSSourceConfig] = []
    if not feeds_root.exists():
        return sources
    for yml_file in sorted(feeds_root.glob("*.yml")):
        raw_list = yaml.safe_load(yml_file.read_text(encoding="utf-8")) or []
        if not isinstance(raw_list, list):
            continue
        for entry in raw_list:
            if not entry.get("enabled", True):
                continue
            try:
                sources.append(
                    RSSSourceConfig(
                        name=entry["name"],
                        url=expand_env(entry["url"]),
                        category=entry["category"],
                    )
                )
            except (KeyError, TypeError) as e:
                logger.warning("跳过缺字段的源条目(%s):%s", e, entry)
                continue
    return sources


def load_config(project_dir: Path | None = None, config_path: str | None = None) -> Config:
    """加载完整配置:data/config.json + feeds/*.yml。

    project_dir=None 时回退到当前工作目录。config_path 非空时覆盖默认 config.json 路径。
    """
    project_dir = Path.cwd() if project_dir is None else Path(project_dir)

    data_dir = project_dir / "data"
    config_file = Path(config_path) if config_path else data_dir / "config.json"
    if not config_file.exists():
        raise FileNotFoundError(f"Config file not found: {config_file}")

    raw = json.loads(config_file.read_text(encoding="utf-8"))
    rsshub_base_url = raw.get("rsshub_base_url")

    return Config(
        ai=AIConfig.model_validate(raw.get("ai", {})),
        categories=raw.get("categories", {}),
        sources=_load_feeds(project_dir / "feeds"),
        outputs=OutputsConfig.model_validate(raw.get("outputs", {})),
        rsshub_base_url=expand_env(rsshub_base_url) if rsshub_base_url else None,
        data_dir=data_dir,
        freshness=FreshnessConfig.model_validate(raw.get("freshness", {})),
        queue=QueueConfig.model_validate(raw.get("queue", {})),
        digest=DigestConfig.model_validate(raw.get("digest", {})),
    )
