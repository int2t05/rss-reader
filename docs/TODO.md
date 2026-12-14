# TODO

## 当前不足

| 编号 | 位置 | 问题 | 严重度 |
|---|---|---|---|
| F1 | `src/sources/x.py` | FxEmbed 依赖 X 的游客接口,单次成功率波动大(2026-12 实测约 15%–50%);teapawt 备用地址当时返回 429,格式未验证。失败账号当天没有新帖,靠 feed 队列在后续运行补回,高产账号可能漏帖 | Important |
| F2 | `feeds/*.yml` | 部分 RSSHub 路由源(B 站/Solidot/V2EX 等)需配 `RSSHUB_BASE_URL`,未配时静默跳过 | Optional |
| F3 | `feeds/research.yml` | Papers with Code 暂无官方 RSS,`papers-other` 由期刊会议源填充 | Optional |
| F4 | `data/summaries/` 与 `docs/_posts/` | 两处归档内容相同(前者只有 11-23 之后的 24 期,后者 79 期),可考虑只保留 `docs/_posts/` | Optional |

## 未来方向

### 功能增强

- **全文抽取**:接入 trafilatura 全文提取(当前仅用 RSS 摘要/正文)
- **Email 发布**:SMTP/IMAP 输出渠道;**钉钉 Webhook**
- **跨日趋势**:SQLite FTS5 全文检索历史简报,识别跨日热点
- **X 列表/搜索订阅**:FxEmbed 目前只支持账号时间线

### 工程优化

- **X 源健康度**:记录每个 X 账号的连续失败天数,长期失败的账号提示停用
- **RSSHub 健康检查**:CI 中探测 `RSSHUB_BASE_URL` 可用性,失败告警
- **主题去重缓存**:LLM 主题去重结果缓存(同标题不重复调用)

### 前端

- **键盘导航**:`j`/`k` 切换条目、`m` 标记已读、`/` 聚焦搜索
- **阅读时长估算**:按条目数给出预计阅读时间
