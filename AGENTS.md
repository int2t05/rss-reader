# AGENTS.md — rss-reader

个人 RSS 聚合与 AI 摘要系统（Python 3.12 + uv + pydantic v2 + 纯静态 HTML/CSS/JS 站点）。领域架构契约以 [CLAUDE.md](./CLAUDE.md) 为准；跨仓库协作、PR 与审查规范见 `../AGENTS.md` 与 [CODING_STANDARDS.md](./CODING_STANDARDS.md)。

## 关键目录与入口

- `src/` — 核心管线与静态站生成器
- `data/config.json` — 唯一分类与预算配置；`data/dedup.db` — SQLite 消费位点（**仅 CI 写入**）
- `feeds/` — RSS 与 X 账号订阅源（`*.yml`，已移除 FluxSift）
- `docs/_posts/` — 每日简报归档（站点唯一数据源）
- `test/` — `pytest` 测试（`test/fixtures/` 存放离线真实抓取样本）
- `.github/workflows/` — `ci.yml`、`daily.yml`、`llm-check.yml`、`pages-deploy.yml`、`deep-module-audit.yml`

## 本仓硬约束

- **`data/dedup.db` 单写者规则**：仅 CI（`daily.yml`）写入并提交；本地跑完若产生变动，执行 `git restore data/dedup.db`，禁止随 PR 提交。
- **真实样本测试**：离线解析测试使用 `test/fixtures/` 真实捕获样本，不写 mock 测试。
- **安全边界**：`api_key_env` 仅保存环境变量名。

## 验证命令

```bash
uv run pytest -m "not network and not llm"
uv run ruff check .
node --check src/publish/assets/app.js
```
