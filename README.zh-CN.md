# rss-reader

[English](README.md) | 简体中文

> 个人信息聚合 + AI 总结系统 — RSS × 两段式 pipeline × 纯静态 GitHub Pages

[![Live Site](https://img.shields.io/badge/Live-GitHub%20Pages-b45d14?style=flat-square)](https://int2t05.github.io/rss-reader/)
[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![uv](https://img.shields.io/badge/uv-4B275F?style=flat-square&logo=uv&logoColor=white)](https://github.com/astral-sh/uv)
[![CI](https://github.com/int2t05/rss-reader/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/int2t05/rss-reader/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green?style=flat-square)](LICENSE)
[![LLM](https://img.shields.io/badge/LLM-OpenAI%20%2F%20DeepSeek-f0daba?style=flat-square)](docs/TECH.md)
[![RSS](https://img.shields.io/badge/sources-feeds-f97316?style=flat-square&logo=rss&logoColor=white)](feeds/)

抓取 RSS 源（含自建源 `auto-trend`、视频源），经两段式 pipeline 产出中文每日简报，直接构建纯静态 HTML 发布到 GitHub Pages 与 Webhook。

**特色**：两段式 pipeline（Tier 1 分类 + 打分 + 摘要 / Tier 2 选取 + 去重）在成本与深度间取得平衡，LLM 调用有界（无 Agent 循环）；DedupStore 跨轮去重（每条目恰好处理一次，无丢弃无重处理）+ 批量主题去重控制 prompt 与时延；6 大类分类树（另 finance/crypto 预留）+ 分类感知阈值保证多样性与重点突出；自建源产出 RSS 即可接入，零适配。

## 快速开始

```bash
uv sync --extra dev
cp .env.example .env  # 填入 OPENAI_API_KEY(必填)
uv run rss-reader --check-config
uv run rss-reader
```

## 使用

```bash
# 完整 pipeline(默认)
uv run rss-reader

# 分阶段
uv run rss-reader --fetch-only
uv run rss-reader --classify-only --limit 10
uv run rss-reader --select-only --limit 15
uv run rss-reader --no-publish

# 测试(无 mock,真实数据)
uv run python -m pytest

# 与 CI 一致:不调用 RSS 或 LLM 服务
uv run pytest -m "not network and not llm"
uv run ruff check .
node --check docs/assets/app.js
```

推送与 PR 会自动执行静态检查、离线测试、浏览器脚本语法检查与纯 Python 静态站点构建（`src/publish/build_site.py`）。完整测试包含真实 RSS/LLM 调用，不在 CI 中运行。

## 架构

```mermaid
flowchart LR
    FEEDS["feeds/*.yml"] --> SRC["Source 层<br/>RSSSource 并发抓取"]
    SRC --> DEDUP["DedupStore<br/>跨轮去重"]
    DEDUP --> T1["Tier 1<br/>分类+打分+摘要 单次 LLM"]
    T1 --> T2["Tier 2<br/>选取+去重 批量主题去重"]
    T2 --> RND["静态站渲染<br/>src/publish/build_site.py"]
    RND --> OUT["GitHub Pages<br/>Webhook<br/>data/summaries/"]
```

**两段式 pipeline**：
- **Tier 1**（队列消费）：每源每日消费未处理条目上限 30 条（DedupStore 为消费位点，断点续传），单次 LLM 分类 + 打分 + 摘要，并发由 `analysis_concurrency` 控制
- **Tier 2**（零 AI）：URL 去重 + 分类感知阈值 + 批量主题去重（分块并发）+ 配额平衡

## 文档

| 文档 | 说明 |
|---|---|
| `docs/PRD.md` | 产品需求（定位、用户故事、分类树、验收标准） |
| `docs/TECH.md` | 技术方案（架构图、模块接口、数据流、存储） |
| `docs/API/README.md` | CLI 接口、配置 schema、数据模型 |
| `docs/FLOW/README.md` | 业务流程 mermaid 图 + 详细数据流描述 |
| `docs/TODO.md` | 不足与未来方向 |

## License

[MIT](LICENSE)
