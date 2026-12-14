# rss-reader

[English](README.md) | 简体中文

> 个人信息聚合 + AI 总结系统 — RSS × 两段式 pipeline × 纯静态 GitHub Pages

[![Live Site](https://img.shields.io/badge/Live-GitHub%20Pages-b45d14?style=flat-square)](https://int2t05.github.io/rss-reader/)
[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![uv](https://img.shields.io/badge/uv-4B275F?style=flat-square&logo=uv&logoColor=white)](https://github.com/astral-sh/uv)
[![CI](https://github.com/int2t05/rss-reader/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/int2t05/rss-reader/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green?style=flat-square)](LICENSE)
[![LLM](https://img.shields.io/badge/LLM-Anthropic%20Messages%20API-f0daba?style=flat-square)](docs/TECH.md)
[![RSS](https://img.shields.io/badge/sources-feeds-f97316?style=flat-square&logo=rss&logoColor=white)](feeds/)

抓取 160 个 RSS/X 源（含自建源 `auto-trend`、FluxSift 与 38 个 X 账号），经两段式 pipeline 产出中文每日简报，直接构建纯静态 HTML 发布到 GitHub Pages 与 Webhook。

**特色**：

- **每日阅读预算**：一期不超过 20 条——单一来源上限 → 分类配额 → 每日总量按名次轮转裁剪，每个分类的头条不会被挤掉
- **今日必读**：分数最高的 3 条单独成节，时间不够只读这一节
- **两段式 pipeline**：Tier 1 分类 + 打分 + 摘要 / Tier 2 选取 + 去重，LLM 调用有界（无 Agent 循环）
- **X 账号订阅**：经 FxEmbed 的 RSS 读取（免密钥），只保留账号本人帖子，转推不进队列
- **断点续传**：DedupStore 跨轮去重，每条目恰好处理一次；Tier 1 失败的条目下次重试
- **7 大类分类树**（另 finance/crypto 预留）+ 分类感知阈值；自建源产出 RSS 即可接入，零适配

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
node --check src/publish/assets/app.js
```

推送与 PR 会自动执行静态检查、离线测试、浏览器脚本语法检查与纯 Python 静态站点构建（`src/publish/build_site.py`）。完整测试包含真实 RSS/LLM 调用，不在 CI 中运行。

## 架构

```mermaid
flowchart LR
    FEEDS["feeds/*.yml"] --> SRC["Source 层<br/>RSSSource / XSource 并发抓取"]
    SRC --> DEDUP["DedupStore<br/>跨轮去重"]
    DEDUP --> T1["Tier 1<br/>分类+打分+摘要 单次 LLM"]
    T1 --> T2["Tier 2<br/>选取+去重+阅读预算"]
    T2 --> RND["静态站渲染<br/>src/publish/build_site.py"]
    RND --> OUT["GitHub Pages<br/>Webhook<br/>data/summaries/"]
```

**两段式 pipeline**：
- **Tier 1**（队列消费）：每源每轮消费未处理条目上限 30 条（DedupStore 为消费位点，断点续传），单次 LLM 分类 + 打分 + 摘要，并发由 `analysis_concurrency` 控制
- **Tier 2**（零 AI）：URL 去重 + 分类感知阈值 + 批量主题去重（分块并发）+ 阅读预算

**阅读预算**（`data/config.json` 的 `digest` 段）：

| 配置 | 默认 | 作用 |
|---|---|---|
| `daily_limit` | 20 | 每日总量 |
| `max_per_source` | 2 | 单一来源在一期内的入选上限 |
| `must_read` | 3 | 今日必读条数 |
| `categories.*.digest_limit` | 2–5 | 每个顶层分类的入选上限 |

**X 账号**（`feeds/x.yml`，38 个）：`labs` 是 14 个 LLM 厂商官方账号（Claude / GPT / Gemini / DeepSeek / Qwen / Kimi / MiniMax / GLM 等），`people` 是 24 个资深开发者与研究者；增删账号直接改文件。FxEmbed 依赖 X 的游客接口、偶发失败，未取到的帖子靠 feed 队列在后续运行补回。

## 文档

| 文档 | 说明 |
|---|---|
| `docs/PRD.md` | 产品需求（定位、用户故事、分类树、阅读预算、验收标准） |
| `docs/TECH.md` | 技术方案（架构图、模块接口、数据流、存储） |
| `docs/API/README.md` | CLI 接口、配置 schema、数据模型、简报 Markdown 格式 |
| `docs/FLOW/README.md` | 业务流程 mermaid 图 + 详细数据流描述 |
| `docs/TODO.md` | 不足与未来方向 |

## License

[MIT](LICENSE)
