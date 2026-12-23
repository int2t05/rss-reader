# CODING_STANDARDS.md

供 `code-review` 的 Standards 轴读取。机械规则由 `uv run ruff check .`（规则见 [pyproject.toml](./pyproject.toml)）与 `node --check src/publish/assets/app.js` 强制，本文件聚焦需审查判断的规则；领域契约详见 [CLAUDE.md](./CLAUDE.md)。

## 1. 架构与数据边界

- **两段式管线**：Tier 1 单次 LLM 调用（分类 + 评分 + 摘要），Tier 2 为零 AI 程序逻辑（分批话题去重除外）；不得引入 Tier 3 Agent 循环或抓取层时间窗过滤。
- **消费位点单写者**：`data/dedup.db` 仅由 CI（`daily.yml`）写入并提交；本地改动必须 `git restore data/dedup.db`。
- **Markdown↔站点契约**：`src/render/markdown.py` 与 `src/publish/build_site.py` 共用简报格式，修改一端须同步更新另一端。
- **保留分类与配置唯一源**：分类树与预算仅存 `data/config.json`，不得删除或收窄 `finance` / `crypto` 保留分类。

## 2. 安全与密钥边界

- 严禁硬编码、读取打印或提交 API Key、`.env`、`cookies`；`api_key_env` 仅保存环境变量名。
- 工作流使用最小权限（只读 CI 为 `contents: read`；审计建单为 `contents: read` + `issues: write`）。

## 3. 测试原则

- 遵循窄接口（seam）验证外部行为与契约，不耦合私有实现细节。
- 禁用 mock 测试：网络/LLM 测试使用真实数据，离线解析测试使用 `test/fixtures/` 中的真实捕获样本。

## 4. 注释底线

- 所有注释使用简洁中文，说明模块/函数职责与非显而易见的意图（路由/决策/时机/原因），避免复述代码本身。
