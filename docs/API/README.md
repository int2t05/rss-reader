# API

rss-reader 是批处理 CLI,无 HTTP 服务。本文档化 CLI 接口、配置 schema、数据模型与简报格式。

## CLI 接口

| 命令 | 说明 | 关键参数 |
|---|---|---|
| `uv run rss-reader` | 完整 pipeline:消费队列 → Tier1 → Tier2 → 渲染 → 落盘 → 发布 | `--no-publish`、`--date`、`--until`、`--limit` |
| `--check-config` | 验证配置,输出分类树、源数量与阅读预算 | - |
| `--fetch-only` | 队列全貌,输出每源条目数 | - |
| `--classify-only` | Tier1 分类+打分+摘要 | `--limit N` |
| `--select-only` | Tier1 + Tier2 选取(标出必读) | `--limit N` |

| 全局参数 | 默认 | 说明 |
|---|---|---|
| `-d, --project-dir PATH` | 当前目录 | 项目根(含 data/、feeds/) |
| `-c, --config PATH` | `data/config.json` | 自定义 config 路径 |
| `-l, --log-level LEVEL` | WARNING | DEBUG/INFO/WARNING/ERROR/CRITICAL |
| `--date YYYY-MM-DD` | - | 回填:跳过 dedup 过滤与标记 |
| `--until YYYY-MM-DD` | - | 与 `--date` 合用:区间合刊 |
| `--limit N` | - | 限制处理条目数(调试) |

退出码:`0` 成功,`1` 配置错误。

## 配置 schema

### `data/config.json`

```jsonc
{
  "ai": {
    "model": "gpt-4o-mini",            // 默认模型(OPENAI_MODEL 环境变量覆盖)
    "api_key_env": "OPENAI_API_KEY",   // 环境变量名(非 key 本身)
    "base_url": null,                  // 自定义端点(不带 /v1,SDK 自拼 /v1/messages;OPENAI_BASE_URL 覆盖)
    "analysis_concurrency": 20         // Tier1 并发
  },
  "rsshub_base_url": null,             // 未配置时跳过 RSSHub 路由源
  "freshness": { "max_age_days": 7 },  // Tier2 时效硬截止
  "queue": { "max_per_source": 30 },   // 每源每轮最多消费多少条未处理条目
  "digest": {
    "daily_limit": 20,                 // 每日总量
    "max_per_source": 2,               // 单一来源在一期内的入选上限
    "must_read": 3                     // 今日必读条数(0 = 不要必读节)
  },
  "categories": {                      // 顺序即简报分节顺序
    "ai-research": {
      "enabled": true,
      "display_name": "AI 研究",
      "threshold": 7.0,                // Tier2 分数阈值
      "digest_limit": 5,               // 该顶层分类的入选上限
      "children": ["ai-vendor", "ai-researcher", "ai-papers"]
    }
  },
  "outputs": {
    "github_pages": true,
    "webhook": [
      {"type": "feishu", "url": "https://..."},
      {"type": "slack", "url": "https://..."}
    ]
  }
}
```

未写的段取默认值:`freshness.max_age_days=7`、`queue.max_per_source=30`、`digest` 20/2/3;`ai` 缺省为 `gpt-4o-mini` / `OPENAI_API_KEY` / 并发 5。

### `feeds/*.yml`

```yaml
- name: Anthropic News                # 必填
  url: https://...rss.xml             # 必填,支持 ${VAR}
  category: ai-research/ai-vendor     # 必填,分类路径
  enabled: true                       # 可选,默认 true
```

| URL 形态 | 源类型 |
|---|---|
| `https://fixupx.com/<handle>/feed.xml`(或 `fxtwitter.com`) | `XSource`:镜像轮询,只保留本人帖子 |
| `/solidot` 等以 `/` 开头 | RSSHub 路由,需 `rsshub_base_url`,否则跳过 |
| 其他 `http(s)://` | `RSSSource` 直链 |

## 数据模型

```python
class ContentItem:
    id: str                  # "rss_<source_slug>_<entry_hash>"
    title: str
    url: str
    content: str             # 纯文本(HTML 已剥离)
    author: str
    published_at: datetime
    category: str | None     # 源级 category hint
    metadata: dict           # {feed_name, tags, handle?}
    processing: ItemProcessing | None

    source: str              # 属性:来源标识(feed_name,缺失时退回 id)
    source_label: str        # 属性:来源显示名(X 帖子为 "名称 (@账号)")

class ItemProcessing:
    analysis: ContentAnalysis | None

class ContentAnalysis:       # Tier1 输出
    category_path: str       # "ai-research/ai-papers"
    score: float             # 0-10
    summary: str             # 一句话摘要
    tags: list[str]
    failed: bool             # True = LLM 调用或解析失败,不推进消费位点

class CategoryConfig:
    name: str
    enabled: bool
    display_name: str        # 中文显示名
    threshold: float
    digest_limit: int
    children: list[str]
```

## 简报 Markdown 格式

`src/render/markdown.py` 产出、`src/publish/build_site.py` 解析,两边必须同步:

```
# 每日简报 · 2026-12-14

**本期精选**：20 条

## 今日必读 {#must-read}

### [新闻句](https://arxiv.org/abs/2612.00001)

*分类 论文科研 · 来源 arXiv cs.AI · 发布于 12月14日*

## AI 研究 {#ai-research}

### [新闻句](https://openai.com/news/astra)

*来源 OpenAI Blog · 发布于 12月14日*
```

| 元素 | 规则 |
|---|---|
| 分节 | `## 显示名 {#slug}`;必读节 slug 固定为 `must-read` |
| 条目 | `### [标题](url)`,标题以 `研究相关：` 开头时页面显示研究相关徽标 |
| 附注行 | `*分类 X · 来源 Y · 发布于 M月D日*`,按 ` · ` 分隔;来源可带 `(@handle)` |
| 条目 ID | 新版取规范化 URL 的 SHA1 前 12 位;旧版简报沿用 `日期-序号` |

## 环境变量

| 变量 | 必填 | 说明 |
|---|---|---|
| `OPENAI_API_KEY` | 是 | LLM API key |
| `OPENAI_BASE_URL` | 否 | 自定义网关端点(不带 `/v1`) |
| `OPENAI_MODEL` | 否 | 覆盖 config 中的 model |
| `RSSHUB_BASE_URL` | 否 | RSSHub 实例 URL |
| `FLUXSIFT_FEED_URL` | 否 | FluxSift 自建视频源 RSS 地址(含 token) |

## Webhook 类型

| type | payload 格式 | 说明 |
|---|---|---|
| `feishu` | `{"msg_type": "text", "content": {"text": ...}}` | 飞书/Lark |
| `slack` | `{"text": ...}` | Slack |
| `discord` | `{"content": ...}` | Discord |
| `custom` | `{"content": ...}` | 自定义(直接 POST JSON) |

## LLM 配置(与 Claude Code 同凭证机制)

```bash
# .env
OPENAI_API_KEY=sk-xxx                                 # 火山方舟 API key
OPENAI_BASE_URL=https://...apigateway.../compatible   # Anthropic 协议网关(带不带 /v1 均可)
OPENAI_MODEL=glm-5.2                                  # 覆盖 config.json 默认 gpt-4o-mini
```

CI(GitHub Actions)通过 repository secrets 注入同名变量,见 `.github/workflows/daily.yml`。
