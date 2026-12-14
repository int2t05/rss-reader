# FLOW

## 完整 pipeline

```mermaid
flowchart TB
    START([uv run rss-reader]) --> LOAD[load_config<br/>config.json + feeds/*.yml]
    LOAD --> FETCH[_gather_fetches<br/>抓取并发 20,消费 feed 队列]
    FETCH --> DEDUP[DedupStore 过滤已消费<br/>每源截前 queue.max_per_source 条]
    DEDUP --> T1[ContentClassifier.classify_batch<br/>Tier1: 单次 LLM 分类+打分+摘要]
    T1 --> T2[ContentSelector.select<br/>Tier2: 选取+去重+阅读预算]
    T2 --> MUST[pick_must_read<br/>今日必读]
    MUST --> RND[render_markdown<br/>必读节 + 分类分节]
    RND --> SUM[SummaryStore.save<br/>data/summaries/]
    RND --> PUB[_publish<br/>Pages + Webhook]
    PUB --> MARK[DedupStore.mark_processed<br/>只标记 Tier1 成功的条目]
    MARK --> DONE([Pipeline complete])
```

**数据流**:输入无 → 输出 `data/summaries/YYYY-MM-DD.md` + `docs/_posts/YYYY-MM-DD-daily-briefing.md` + webhook 推送 + `dedup.db` 新增 item_id 记录。

## Source 消费(feed 队列)

```mermaid
flowchart TB
    CFG[RSSSourceConfig] --> BUILD[build_source]
    BUILD --> ISX{X feed 地址?}
    ISX -->|是| X[XSource<br/>fixupx → fxtwitter → teapawt<br/>两轮,只留本人帖子]
    ISX -->|否| ISRSSHUB{url 以 / 开头?}
    ISRSSHUB -->|是| HASBASE{rsshub_base_url?}
    HASBASE -->|是| MERGE[合并 url = base + path]
    HASBASE -->|否| SKIP[返回 None,跳过]
    MERGE --> RSS[RSSSource]
    ISRSSHUB -->|否| RSS
    RSS --> PARSE[parse_feed<br/>feedparser + HTML 转纯文本]
    X --> PARSE
    PARSE --> ENTRY{每条 entry}
    ENTRY --> DATE[_parse_date<br/>published → updated → created]
    DATE -->|有日期| ITEM[ContentItem]
    DATE -->|无日期| SKIP2[跳过]
```

**数据流**:输入 `RSSSourceConfig`,输出 `list[ContentItem]`(feed 全量)。已消费判定与每轮上限由编排层做(`_fetch_queue`),不在 Source 层。X 源在解析后按链接里的账号名过滤掉转推,链接统一为 `https://x.com/<账号>/status/<id>`。

## Tier 1:分类 + 打分 + 摘要

```mermaid
flowchart LR
    ITEMS[list[ContentItem]] --> BATCH[classify_batch<br/>Semaphore 并发]
    BATCH --> PROMPT[system + user prompt<br/>注入发布时间(距今天数)与来源]
    PROMPT --> LLM[LLM complete]
    LLM --> PARSE[parse_json_response]
    PARSE -->|失败| RETRY[修复重试一次]
    RETRY --> PARSE2[parse_json_response]
    PARSE -->|成功| RESULT[ContentAnalysis<br/>category_path + score + summary + tags]
    PARSE2 -->|失败| DEFAULT[占位 analysis<br/>score=0.0, failed=True]
    RESULT --> SET[item.processing.analysis = result]
    DEFAULT --> SET
```

**数据流**:输入 `list[ContentItem]`(无 analysis),输出同列表(原地填充 `processing.analysis`)。system prompt 按时效降分(研究相关豁免)、研究兴趣加权、短帖低分与 X 帖子写法;单条失败写入 `failed` 占位分析,不中断,且该条目不会被标记为已消费。

## Tier 2:选取 + 去重 + 阅读预算

```mermaid
flowchart TB
    IN[带 analysis 的 items] --> D1[dedup_by_url<br/>URL 规范化 + 保留高分]
    D1 --> D2[_filter_by_age<br/>时效硬截止]
    D2 --> D3[_filter_by_threshold<br/>分类感知阈值]
    D3 --> D4[_topic_dedup<br/>按大类分块 30/批并发]
    D4 --> D5[_apply_quota<br/>来源上限 → 分类配额 → 每日总量]
    D5 --> OUT[≤ daily_limit 条精选]
    OUT --> MUST[pick_must_read<br/>分数最高 N 条,来源不重复]
```

**数据流**:
1. `normalize_url` 去 fragment/追踪参数/统一 https/小写 host,同 URL 保留分数最高
2. 时效硬截止:距今超过 `max_age_days` 的条目丢弃,回填模式以回填日期为基准
3. 每分类独立 threshold(ai-research 7.0 / tech-news 4.0 / x 6.0),低于阈值丢弃
4. 按大类分组,分块(30/批)并发,每批一次 LLM 调用判断同事件,保留高分
5. 阅读预算:每个顶层分类按分数降序取前 `digest_limit` 条(同一来源最多 `max_per_source` 条);合计超过 `daily_limit` 时按分类内名次轮转裁剪,配置顺序决定同名次内的先后
6. 必读:已选条目按分数降序,每个来源至多一条,取 `must_read` 条

## 中文渲染 + 发布

```mermaid
flowchart LR
    ITEMS[带 analysis 的 items + 必读] --> MD[render_markdown<br/>必读节 + 分类分节]
    MD --> SUM[SummaryStore.save<br/>data/summaries/]
    MD --> PAGES[GitHubPagesPublisher<br/>docs/_posts/]
    MD --> HOOK{webhook 配置?}
    HOOK -->|是| WH[WebhookPublisher 并发]
    HOOK -->|否| SKIP[跳过]
    PAGES --> SITE[pages-deploy.yml<br/>build_site → docs/_site]
```

**数据流**:`render_markdown` 先写 `## 今日必读 {#must-read}`(附注带所属分类),再按配置顺序写各分类节;每条是 `### [新闻句](url)` + `*来源 … · 发布于 …*`。站点生成器解析同一格式,生成首页、每日页与日历页。

## 分类配置加载

`data/config.json` 的 `categories` 段 → `CategoryRegistry` 过滤未启用分类、保留配置顺序 → 供 Tier1 prompt 分类树、Tier2 阈值与配额、渲染分节顺序使用。分类树只有这一份配置,没有目录覆盖。
