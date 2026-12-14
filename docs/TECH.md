# TECH

## 技术栈

Python 3.12+ · uv · httpx · feedparser · pydantic v2 · anthropic SDK · tenacity · rich · PyYAML · python-dotenv · sqlite3

前端:纯静态 HTML/CSS/JS,由 `src/publish/build_site.py` 直接生成(无 Jekyll、无 Node 构建)

LLM:Anthropic Messages 协议端点(本项目用 GLM via 火山 API 网关,与 Claude Code 同凭证机制:`.env` 配 `OPENAI_API_KEY`/`OPENAI_BASE_URL`/`OPENAI_MODEL`)

## 系统架构

```mermaid
flowchart TB
    subgraph 配置
        CFG[data/config.json<br/>ai · queue · digest · freshness · categories · outputs]
        FEEDS[feeds/*.yml 210 源]
    end

    subgraph Source
        FACTORY[build_source 工厂<br/>X feed / RSSHub 路由 / 直链]
        RSS[RSSSource<br/>每源全量抓取]
        XSRC[XSource<br/>镜像轮询 + 只留本人帖子]
    end

    subgraph Tier1
        CLS[ContentClassifier<br/>单次 LLM 分类+打分+摘要]
    end

    subgraph Tier2
        SEL[ContentSelector<br/>URL去重→时效→阈值→主题去重→阅读预算]
        MUST[pick_must_read]
    end

    subgraph 输出
        RND[render_markdown]
        SUM[SummaryStore]
        PAGES[GitHubPagesPublisher<br/>docs/_posts]
        SITE[build_site<br/>纯静态 HTML]
        HOOK[WebhookPublisher]
    end

    subgraph 存储
        DEDUP[DedupStore<br/>SQLite WAL]
    end

    CFG --> FACTORY
    FEEDS --> FACTORY
    FACTORY --> RSS
    FACTORY --> XSRC
    RSS --> DEDUP
    XSRC --> DEDUP
    DEDUP -->|过滤已处理| CLS
    CLS --> SEL
    SEL --> MUST
    MUST --> RND
    RND --> SUM
    RND --> PAGES
    RND --> HOOK
    PAGES --> SITE
    ORCH[orchestrator] -->|mark_processed<br/>失败的条目不标记| DEDUP
```

## 模块

### Source 层(`src/sources/`)

```python
class Source(Protocol):
    config: RSSSourceConfig
    category: str
    async def fetch(self) -> list[ContentItem]: ...  # feed 全量(队列)

class RSSSource:   # fetch():feed 全量,无时间窗过滤;正文与标题转纯文本
class XSource:     # feed_urls():fixupx → fxtwitter → teapawt;fetch():只含本人帖子

def build_source(config, rsshub_base_url, http_client) -> RSSSource | XSource | None
```

`build_source` 按 URL 形态选源:X feed 地址走 `XSource`;`/` 开头走 RSSHub(无 base_url 则跳过);其余直链。

`XSource` 按域名顺序尝试,两轮(轮间等 10 秒),单次超时 20 秒;全部失败返回空列表并记 warning,未取到的条目留在 feed 队列里下次再取。实测(2026-12)FxEmbed 单次成功率波动很大(约 15%–50%),所以必须多域名多轮。

### 配置(`src/config.py`)

```python
class Config(BaseModel):
    ai: AIConfig                  # model、api_key_env、base_url、analysis_concurrency
    categories: dict[str, dict]   # 原始分类段,交给 CategoryRegistry
    sources: list[RSSSourceConfig]
    outputs: OutputsConfig
    rsshub_base_url: str | None
    data_dir: Path
    freshness: FreshnessConfig    # max_age_days
    queue: QueueConfig            # max_per_source
    digest: DigestConfig          # daily_limit、max_per_source、must_read
```

加载 `data/config.json` + `feeds/*.yml`,支持 `${VAR}` 展开。分类树只在 config.json 维护一份。

### AI 客户端(`src/ai/client.py`)

`AIClient(AIConfig)`:Anthropic Messages 协议(`/v1/messages`,Bearer 认证,正文取 text block),`tenacity` 重试 429/5xx/超时(3 次指数退避,4xx 不重试)。`OPENAI_MODEL` / `OPENAI_BASE_URL` 环境变量覆盖配置。

### Tier 1(`src/ai/classifier.py`)

```python
class ContentClassifier:
    async def classify_and_score(self, item, now=None) -> None       # 原地填 analysis
    async def classify_batch(self, items, now=None) -> list[ContentItem]  # 并发
```

单次 LLM 合并分类+打分+摘要,JSON 修复重试一次。user prompt 注入发布时间(含距今天数)与来源(X 带 @账号);system prompt 携带时效降分(研究相关豁免)、研究兴趣加权、短帖低分与 X 帖子写法。失败时写入 `failed=True` 的占位分析(分数 0),不抛异常。

### Tier 2(`src/ai/selector.py`)

```python
class ContentSelector:
    def __init__(self, categories, client=None, *, max_age_days=7, daily_limit=20, max_per_source=2)
    async def select(self, items, use_llm_dedup=True, now=None) -> list[ContentItem]

def pick_must_read(items, count) -> list[ContentItem]
```

五步:`dedup_by_url` → `_filter_by_age` → `_filter_by_threshold` → `_topic_dedup`(按大类分块 30/批并发)→ `_apply_quota`。

阅读预算的裁剪规则:每个顶层分类按分数降序取前 `digest_limit` 条(同一来源最多 `max_per_source` 条);合计超过 `daily_limit` 时按分类内名次轮转(各分类第 1 名先入选,再第 2 名…),配置顺序决定同名次内的先后。必读从已选条目中按分数降序挑,每个来源至多一条。

### 渲染(`src/render/markdown.py`)

```python
def render_markdown(items, date, period=None, category_labels=None, must_read=None) -> str
```

输出 `# 每日简报 · 日期` → `**本期精选**：N 条` → `## 今日必读 {#must-read}` → 各分类节(顺序 = 配置顺序)。每条:`### [新闻句](原文链接)` + `*来源 X · 发布于 M月D日*`。分数与标签不出现在阅读面。格式细节见 CLAUDE.md「Briefing Markdown ↔ site contract」。

### 发布(`src/publish/`)

```python
class GitHubPagesPublisher:
    def publish(self, content, date) -> Path      # docs/_posts/YYYY-MM-DD-daily-briefing.md,纯 Markdown

class WebhookPublisher:
    async def publish(self, content) -> list[tuple[bool, str | None]]  # 并发

def build_site(docs_dir="docs", out_dir=None) -> Path   # docs/_posts/*.md → docs/_site/
```

`build_site` 兼容旧版简报(front matter、分数/摘要/标签列表、无来源附注),生成首页(最新一期)、每日页与日历页,静态资源来自 `src/publish/assets/`。新版条目 ID 取规范化 URL 的哈希,旧版沿用「日期-序号」,已读标记因此跨重建保持。

### 站点阅读工具(`src/publish/assets/`)

- **已读状态**:localStorage 按日期分键 `rss-reader-read:<YYYY-MM-DD>` 存条目 ID;点击标题或「标记已读」切换,「全部标为已读」整期标记
- **筛选**:关键词(标题/来源/账号/域名/分类)、仅看未读、只看必读、研究相关,纯前端隐藏
- **目录高亮**:IntersectionObserver 标记当前分节
- **日历**:每天 chip 带条数,已读 ID 数 ≥ 条数时变色
- **主题**:`rss-reader-theme` 持久化,默认跟随系统

### 持续集成

`ci.yml` 在 `main` 推送与 PR 上验证锁定的依赖(`uv.lock`)、Ruff、离线 pytest、站点 JavaScript 语法和静态站点构建,不需要服务凭证。`daily.yml` 每天三个错峰窗口运行,当天已有简报时兜底窗口跳过。`pages-deploy.yml` 在 `docs/_posts/**` 或 `src/publish/**` 变更后构建并部署 Pages。

## 数据流

```mermaid
sequenceDiagram
    participant M as orchestrator
    participant S as Source
    participant D as DedupStore
    participant T1 as Classifier
    participant T2 as Selector
    participant R as Render
    participant P as Publish

    M->>S: fetch()(feed 全量,抓取并发 20)
    S-->>M: 每源未处理前 queue.max_per_source 条,合并
    M->>D: batch_unprocessed(item_ids)
    D-->>M: 过滤已处理
    M->>T1: classify_batch(items, now)
    T1-->>M: items 带 analysis
    M->>T2: select(items, use_llm_dedup=True, now)
    T2-->>M: ≤ daily_limit 条精选
    M->>R: render_markdown(selected, must_read)
    R-->>M: 中文 Markdown
    M->>P: save + publish
    M->>D: mark_processed(Tier1 成功的条目)
```

## 存储

| 数据 | 方案 | 路径 |
|---|---|---|
| 每日总结(本地) | Markdown | `data/summaries/YYYY-MM-DD.md`(gitignore,CI force-add) |
| 每日简报(站点数据源) | Markdown | `docs/_posts/YYYY-MM-DD-daily-briefing.md` |
| 去重状态 | SQLite(WAL) | `data/dedup.db` |
| 读者已读状态 | localStorage | 浏览器本地,键 `rss-reader-read:<date>` |
| 主配置 | JSON | `data/config.json` |
| 源配置 | YAML | `feeds/*.yml`(7 文件,210 源,其中 X 账号 38 个) |

## 安全

- API key:存 `.env`,`api_key_env` 仅存环境变量名
- `trust_env=False`:所有 httpx 客户端禁用系统代理(CI 友好)
- 速率:`analysis_concurrency` Semaphore(当前 20);抓取并发 20;`tenacity` 对 429/5xx/超时指数退避(3 次)
- 队列消费:每源每轮上限 `queue.max_per_source`,超限条目下次运行继续,无丢弃
- 外部文本:RSS 标题/正文转纯文本后再进 prompt;渲染时转义 Markdown,站点输出统一 HTML 转义,只接受 HTTP(S) 链接
