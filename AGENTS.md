# AGENTS.md — rss-reader

个人 RSS 聚合与 AI 摘要系统（Python 3.12 + uv + pydantic v2 + 纯静态 HTML/CSS/JS 站点）。

领域架构契约（两段式管线、消费位点、每日阅读预算、Prompt 规则、Markdown↔站点格式契约）以 [CLAUDE.md](./CLAUDE.md) 为准。

## 默认分支与关键目录

- **默认分支**：`main`（临时 PR 分支统一以 `main` 为目标分支，严禁直推 `main`）。
- `src/` — 核心管线与静态站生成器（`main.py`、`orchestrator.py`、`sources/`、`ai/`、`processing/`、`render/`、`publish/`、`storage/`、`utils/`）
- `data/config.json` — 唯一分类与预算配置；`data/dedup.db` — SQLite 消费位点（**仅 CI 写入**）
- `feeds/` — RSS 与 X 账号订阅源（`*.yml`）
- `docs/_posts/` — 每日简报归档（站点唯一数据源）
- `test/` — `pytest` 测试（`test/fixtures/` 存放离线真实抓取样本）
- `.github/workflows/` — `ci.yml`（已有，勿覆盖）、`daily.yml`、`llm-check.yml`、`pages-deploy.yml`、`deep-module-audit.yml`

## 核心保留约束

- **`data/dedup.db` 单写者规则**：仅 CI（`daily.yml`）写入并提交 `data/dedup.db`。本地运行管线后若产生变动，执行 `git restore data/dedup.db`，禁止随 PR 提交。
- **离线验证集合（与 CI 一致）**：`uv run pytest -m "not network and not llm"`、`uv run ruff check .`、`node --check src/publish/assets/app.js`。
- **安全边界**：严禁读取、打印或提交任何密钥、`.env`、`cookies`；`api_key_env` 仅保存环境变量名。

## 角色分工与协作流程

- **主代理（协调与决策）**：负责任务拆解、派单、汇总验证证据、PR 合并与清理。
- **开发代理**：`Codex CLI` 优先（固定使用 `-s workspace-write`，禁用已废弃的 `--full-auto`）；负责实现、根因修复与测试。
- **审查与验证代理**：独立子代理负责双轴 `code-review`（Standards 轴对照 [CODING_STANDARDS.md](./CODING_STANDARDS.md)，Spec 轴对照关联 Issue 与 `CLAUDE.md` 契约）与验证；**严禁实现代理自审**，审查结论须回写至 PR 正文。

## 深模块测试原则

- 新增单元/集成测试只穿过模块的窄接口（seam）验证外部行为与契约，避免复述内部实现细节。
- 遵循 `CLAUDE.md` 的真实数据测试约定：离线解析测试使用 `test/fixtures/` 真实捕获样本，不写 mock 测试。

## 验证命令

```bash
uv run pytest -m "not network and not llm"
uv run ruff check .
node --check src/publish/assets/app.js
```

## PR 自动合并门槛与清理

满足以下 **4 条门槛** 时方可自动合并（任一未过则暂停并交人工确认）：
1. 独立双轴 `code-review` 通过且结论已回写 PR 正文（无未解决阻塞项）；
2. GitHub CI（`ci.yml`）全绿；
3. 纯双向门（two-way door）：不含 `data/dedup.db` 改动、阅读预算/架构契约破坏、工作流权限扩大或不可逆数据变更；
4. PR 净改动 `<= 300` 行。

合入后执行彻底清理：
`gh pr merge --delete-branch` → 清理对应子代理 `worktree` → `git worktree prune` → `git fetch --prune origin` → `git branch -d <本地临时分支>` → `git pull --ff-only origin main`。

## Windows PowerShell 排障备注

- 若 `gh` 或 `git push` 在 Windows PowerShell 下报 TLS/证书错误，可仅在当前命令进程临时清除：`Remove-Item Env:SSL_CERT_FILE, Env:GIT_SSL_CAINFO, Env:http_proxy, Env:https_proxy -ErrorAction SilentlyContinue`。
