# rss-reader

English | [简体中文](README.zh-CN.md)

[![Live Site](https://img.shields.io/badge/Live-GitHub%20Pages-b45d14?style=flat-square)](https://int2t05.github.io/rss-reader/)
[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![uv](https://img.shields.io/badge/uv-4B275F?style=flat-square&logo=uv&logoColor=white)](https://github.com/astral-sh/uv)
[![CI](https://github.com/int2t05/rss-reader/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/int2t05/rss-reader/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green?style=flat-square)](LICENSE)

Personal RSS aggregation and AI daily briefing system — RSS feeds x two-stage LLM pipeline x pure static HTML on GitHub Pages.

Fetches RSS sources (including self-hosted feeds like `auto-trend` and video feeds), produces daily briefings via a bounded two-stage pipeline, and publishes to GitHub Pages and Webhooks.

**Highlights**: Two-stage pipeline (Tier 1 classification + scoring + summarization / Tier 2 selection + deduplication) balances cost and depth with bounded LLM calls (no unbounded agent loops); `DedupStore` (SQLite WAL) ensures each item is processed once across runs; batch topic deduplication controls prompt size; 6 primary categories with category-aware thresholds preserve diversity.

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
node --check docs/assets/app.js
```

## Architecture

```mermaid
flowchart LR
    FEEDS["feeds/*.yml"] --> SRC["Source Layer<br/>Concurrent RSS Fetch"]
    SRC --> DEDUP["DedupStore<br/>SQLite WAL"]
    DEDUP --> T1["Tier 1<br/>Classify + Score + Summarize"]
    T1 --> T2["Tier 2<br/>Select + Batch Topic Dedup"]
    T2 --> RND["Static HTML Builder<br/>src/publish/build_site.py"]
    RND --> OUT["GitHub Pages / Webhook / data/summaries/"]
```

- **Tier 1 (Queue Consumption)**: Consumes up to 30 unseen items per feed daily using `DedupStore` checkpoints, running single-shot LLM classification, scoring, and summarization concurrently (`analysis_concurrency`).
- **Tier 2 (Zero AI)**: URL deduplication, category-aware thresholds, chunked batch topic deduplication, and quota balancing.
- **Static Site**: Pure Python renderer (`src/publish/build_site.py`) generates a 3-column editorial static site + calendar archive directly under `docs/` without Ruby/Jekyll.

## Documentation

| Doc | Description |
| --- | --- |
| [docs/PRD.md](docs/PRD.md) | Product requirements (goals, user stories, taxonomy, acceptance criteria) |
| [docs/TECH.md](docs/TECH.md) | Technical architecture, module interfaces, data flow, storage |
| [docs/API/README.md](docs/API/README.md) | CLI flags, config schema, data models |
| [docs/FLOW/README.md](docs/FLOW/README.md) | Pipeline Mermaid diagrams and detailed data flows |
| [docs/TODO.md](docs/TODO.md) | Known limitations and roadmap |

## License

[MIT](LICENSE)
