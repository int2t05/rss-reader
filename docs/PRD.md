# PRD

## 定位

个人信息聚合 + AI 总结系统。抓取 RSS 源,经两段式 pipeline 产出中文每日简报,发布到 GitHub Pages 与 Webhook。面向单人使用,批处理 cron 形态,无常驻服务。

核心约束:**每日简报是给人读的**——篇幅有上限,先给必读,再看分类。

## 用户故事

- 每日 10 分钟掌握 AI/CS/论文/工程/视频/X 动态,一期不超过 20 条
- 打开先看「今日必读」3 条,时间不够只读这一节
- 关注 LLM 厂商(Claude / GPT / Gemini / DeepSeek / GLM 等)与资深开发者的 X 动态,只看本人发帖
- 按分类查看简报,同事件多源合并,论文门槛高于新闻
- 阅读面:逐条标记已读,只看未读/必读/研究相关,关键词筛选;日历页看哪些天已读完

## 功能边界

### 已实现

- **RSS 聚合**:任意 RSS/Atom,`${VAR}` 展开,可选 RSSHub 路由;feed 即消息队列(无时间窗过滤),每源每轮消费上限 `queue.max_per_source`(默认 30),断点续传;正文统一转纯文本
- **X 账号订阅**:FxEmbed RSS(免密钥),镜像域名 + 备用 RSS 轮询,只保留账号本人帖子,链接统一为 x.com 永久链接
- **分类体系**:7 大类(另 finance/crypto 预留)+ 子类,分类感知阈值;配置顺序即分节顺序
- **Tier 1**:单次 LLM 分类 + 打分 + 摘要;失败的条目不推进消费位点,下次重试
- **Tier 2**:URL 去重 + 分类阈值 + 批量主题去重 + 阅读预算(单一来源上限 → 分类配额 → 每日总量)
- **今日必读**:已选条目中分数最高的 N 条(每个来源至多一条),单独成节置于最前
- **中文渲染**:分类名用中文显示名;每条以简体中文一句新闻作为原文链接名;附注行给出来源(X 带 @账号)与发布日期;阅读面隐藏内部评分与标签
- **阅读面**:桌面三栏(本期分类 / 正文 / 近期归档),窄屏单栏;必读卡片、已读标记与进度、筛选、关键词搜索、目录高亮、深浅主题;日历归档按月分卡,整期已读的日子变色
- **发布**:GitHub Pages(纯静态 HTML)+ Webhook(飞书/Slack/Discord/自定义,并发)
- **落盘**:`data/summaries/YYYY-MM-DD.md` + `docs/_posts/YYYY-MM-DD-daily-briefing.md`
- **回填**:`--date YYYY-MM-DD` 指定日期产出简报,跳过 dedup 过滤与标记
- **跨轮去重**:DedupStore(SQLite,WAL);网络重试:tenacity 对 429/5xx/超时指数退避

### 未实现

- 全文抽取(当前仅用 RSS 摘要/正文)
- Email 发布(SMTP/IMAP)、钉钉 Webhook

## 分类树

```mermaid
flowchart LR
    ROOT[7 大类] --> AI[ai-research<br/>AI 研究 7.0/5]
    ROOT --> RES[research<br/>论文科研 7.0/4]
    ROOT --> SYS[systems<br/>系统工程 5.0/3]
    ROOT --> DEV[dev-community<br/>开发者社区 5.0/3]
    ROOT --> NEWS[tech-news<br/>科技资讯 4.0/3]
    ROOT --> VID[video<br/>视频 4.0/2]
    ROOT --> X[x<br/>X 动态 6.0/4]
    AI --> A1[ai-vendor 厂商]
    AI --> A2[ai-researcher 研究者]
    AI --> A3[ai-papers 论文]
    RES --> R1[arxiv-cs]
    RES --> R2[arxiv-stat]
    RES --> R3[arxiv-other]
    RES --> R4[papers-other 期刊会议]
    SYS --> S1[eng-blog]
    SYS --> S2[framework]
    SYS --> S3[cn-tech]
    DEV --> D1[github-trending]
    DEV --> D2[github-topics]
    DEV --> D3[forums]
    DEV --> D4[reddit]
    NEWS --> N1[cn-news]
    NEWS --> N2[en-news]
    VID --> V1[bilibili]
    VID --> V2[youtube]
    VID --> V3[fluxsift]
    X --> X1[labs 官方账号]
    X --> X2[people 资深开发者与研究者]
```

括号内为 `threshold / digest_limit`。分类配额按顶层分类计(同一大类下的子类共享配额)。`finance`/`crypto` 预留(`enabled: false`),启用零代码改动。

## 阅读预算

| 配置 | 默认 | 作用 |
|---|---|---|
| `digest.daily_limit` | 20 | 每日总量;超出时按分类内名次轮转裁剪,每个分类的头条优先保留 |
| `digest.max_per_source` | 2 | 单一来源在一期内的入选上限,防止高产源刷屏 |
| `digest.must_read` | 3 | 今日必读条数 |
| `categories.*.digest_limit` | 见分类树 | 每个顶层分类的入选上限 |

## 验收标准

- `uv run rss-reader --check-config` 输出分类树、源数量与阅读预算
- `uv run rss-reader` 完整 pipeline,产出 `data/summaries/` 与 `docs/_posts/`,条目数不超过 `digest.daily_limit`
- `uv run python -m pytest` 全量通过(无 LLM/网络 mock,真实数据)
- 日 LLM 调用有界:Tier1 每条 1 次 + 批量主题去重,无 Tier 3 Agent 循环
- GitHub Actions daily.yml 跑通,pages-deploy.yml 构建部署静态站点
- 阅读面:必读节、筛选、已读标记、目录高亮、日历已读状态在桌面与窄屏、深浅主题下均可用(人工验收)
