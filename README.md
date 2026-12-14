# rss-reader

English | [简体中文](README.zh-CN.md)

[![Live Site](https://img.shields.io/badge/Live-GitHub%20Pages-b45d14?style=flat-square)](https://int2t05.github.io/rss-reader/)
[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![uv](https://img.shields.io/badge/uv-4B275F?style=flat-square&logo=uv&logoColor=white)](https://github.com/astral-sh/uv)
[![CI](https://github.com/int2t05/rss-reader/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/int2t05/rss-reader/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green?style=flat-square)](LICENSE)

Personal RSS aggregation and AI daily briefing system — RSS feeds x two-stage LLM pipeline x pure static HTML on GitHub Pages.

Fetches RSS sources (including self-hosted feeds like `auto-trend`, video feeds and X accounts), produces daily briefings via a bounded two-stage pipeline, and publishes to GitHub Pages and Webhooks.

**Highlights**:

- **Daily reading budget**: at most 20 items per issue — per-source cap → per-category cap → daily total trimmed round-robin by rank, so every category's top item survives
- **Must-read**: the 3 highest-scoring items get their own section at the top
- **Two-stage pipeline**: Tier 1 classification + scoring + summarization / Tier 2 selection + deduplication, with bounded LLM calls (no agent loops)
- **X accounts**: read through FxEmbed RSS (no API key), only the account's own posts — reposts never enter the queue
- **Checkpoint resume**: `DedupStore` (SQLite WAL) ensures each item is processed once; items whose Tier 1 failed are retried next run
- **7 primary categories** with category-aware thresholds (plus reserved `finance` / `crypto`); self-hosted sources plug in by producing RSS

## Quick Start

```bash
uv sync --extra dev
cp .env.example .env  # Fill in OPENAI_API_KEY (required)
uv run rss-reader --check-config
uv run rss-reader
```

## Usage

```bash
# Full pipeline (default)
uv run rss-reader

# Stage by stage
uv run rss-reader --fetch-only
uv run rss-reader --classify-only --limit 10
uv run rss-reader --select-only --limit 15
uv run rss-reader --no-publish

# Tests (real data, no mocks)
uv run python -m pytest

# Same as CI: offline checks without RSS or LLM calls
uv run pytest -m "not network and not llm"
uv run ruff check .
node --check src/publish/assets/app.js
```

## Architecture

```mermaid
flowchart LR
    FEEDS["feeds/*.yml"] --> SRC["Source Layer<br/>RSSSource / XSource, concurrent fetch"]
    SRC --> DEDUP["DedupStore<br/>SQLite WAL"]
    DEDUP --> T1["Tier 1<br/>Classify + Score + Summarize"]
    T1 --> T2["Tier 2<br/>Select + Dedup + Reading Budget"]
    T2 --> RND["Static HTML Builder<br/>src/publish/build_site.py"]
    RND --> OUT["GitHub Pages / Webhook / data/summaries/"]
```

- **Tier 1 (Queue Consumption)**: Consumes up to 30 unseen items per feed per run using `DedupStore` checkpoints, running single-shot LLM classification, scoring, and summarization concurrently (`analysis_concurrency`).
- **Tier 2 (Zero AI)**: URL deduplication, category-aware thresholds, chunked batch topic deduplication, and the reading budget.
- **Static Site**: Pure Python renderer (`src/publish/build_site.py`) generates a 3-column static site (must-read card, category sections, filters, read marks) + calendar archive under `docs/` without Ruby/Jekyll or a Node build.

**Reading budget** (`digest` section of `data/config.json`):

| Key | Default | Meaning |
| --- | --- | --- |
| `daily_limit` | 20 | Total items per issue |
| `max_per_source` | 2 | Max items from one source per issue |
| `must_read` | 3 | Number of must-read items |
| `categories.*.digest_limit` | 2–5 | Max items per top-level category |

**X accounts** (`feeds/x.yml`, 38 accounts): `labs` holds 14 official LLM vendor accounts (Claude / GPT / Gemini / DeepSeek / Qwen / Kimi / MiniMax / GLM and others), `people` holds 24 senior developers and researchers; edit the file to add or remove accounts. FxEmbed relies on X's guest interface and fails intermittently; missed posts are picked up on later runs through the feed queue.

## Documentation

| Doc | Description |
| --- | --- |
| [docs/PRD.md](docs/PRD.md) | Product requirements (goals, user stories, taxonomy, reading budget, acceptance criteria) |
| [docs/TECH.md](docs/TECH.md) | Technical architecture, module interfaces, data flow, storage |
| [docs/API/README.md](docs/API/README.md) | CLI flags, config schema, data models, briefing Markdown format |
| [docs/FLOW/README.md](docs/FLOW/README.md) | Pipeline Mermaid diagrams and detailed data flows |
| [docs/TODO.md](docs/TODO.md) | Known limitations and roadmap |

## License

[MIT](LICENSE)
