"""两段式 pipeline 编排:消费 RSS 队列 → Tier1 分类+打分+摘要 → Tier2 选取+去重 → 渲染日报 → 落盘+发布。

RSS feed 即消息队列,DedupStore 即消费位点(断点续传),每源每轮消费上限控制成本。
从 CLI 入口(main.py)抽出纯编排逻辑,便于测试与复用。各 run_* 子命令对应 CLI 子命令。
"""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from rich.console import Console
from rich.table import Table

from src.ai.classifier import ContentClassifier
from src.ai.client import AIClient
from src.ai.selector import ContentSelector, pick_must_read
from src.config import Config, load_config
from src.models import ContentItem
from src.processing.categories import CategoryRegistry
from src.publish.pages import GitHubPagesPublisher
from src.publish.webhook import WebhookPublisher
from src.render.markdown import render_markdown
from src.sources.factory import build_source
from src.sources.registry import SourceRegistry
from src.sources.x import HostCircuitBreaker, XSource
from src.storage.dedup import DedupStore
from src.storage.summaries import SummaryStore

logger = logging.getLogger(__name__)
console = Console()  # 结果输出走 stdout,便于管道
err_console = Console(stderr=True)  # 进度/告警走 stderr

# 抓取并发上限:普通 RSS 并发 20;X 源单独低并发 2,避免 38 个账号瞬时打爆上游触发风控
_FETCH_CONCURRENCY = 20
_X_FETCH_CONCURRENCY = 2

# 北京时间(UTC+8):与 daily.yml 防重检查时区一致,避免跨 UTC 零点覆盖前一天简报
_BJ_TZ = timezone(timedelta(hours=8))


def _load(project_dir: Path | None, config_path: str | None) -> Config | None:
    """加载配置,失败时输出错误并返回 None。"""
    try:
        return load_config(project_dir, config_path)
    except FileNotFoundError as e:
        err_console.print(f"[red]Config error:[/red] {e}")
        return None


def _root(project_dir: Path | None) -> Path:
    """项目根目录:未指定时用当前工作目录。"""
    return project_dir or Path.cwd()


def _build_registry(cfg: Config, http_client: httpx.AsyncClient) -> SourceRegistry:
    """从配置构建 SourceRegistry,为本轮 X 源共享同一个 429 熔断器。"""
    registry = SourceRegistry()
    x_breaker = HostCircuitBreaker()
    for src_cfg in cfg.sources:
        registry.register(build_source(src_cfg, http_client, x_breaker=x_breaker))
    return registry


async def _gather_fetches(registry: SourceRegistry) -> list[tuple[str, list[ContentItem]]]:
    """并发执行所有源 fetch,返回按源分组的 (源名, 条目列表)。单源失败记 warning 返回空组。

    普通 RSS 与 X 源使用独立信号量:RSS 保持 20 并发,X 源限制为 2 并发以降低上游风控。
    """
    sources = registry.all()
    rss_sem = asyncio.Semaphore(_FETCH_CONCURRENCY)
    x_sem = asyncio.Semaphore(_X_FETCH_CONCURRENCY)

    async def _fetch_one(source) -> list[ContentItem]:
        sem = x_sem if isinstance(source, XSource) else rss_sem
        async with sem:
            try:
                return await source.fetch()
            except Exception as e:
                logger.warning("Source %s failed: %s", source.config.name, e)
                return []

    results = await asyncio.gather(*(_fetch_one(source) for source in sources))
    return [(source.config.name, items) for source, items in zip(sources, results, strict=True)]


async def _fetch_queue(cfg: Config, dedup_store: DedupStore | None) -> list[ContentItem]:
    """消费 RSS 消息队列:每源取未处理条目的前 queue.max_per_source 条。

    RSS feed 即队列(自带条目保留),DedupStore 即消费位点(已处理记录)。
    每源每轮上限控制 Tier1 成本;超限条目不标记,下次运行从位点继续。
    """
    async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
        registry = _build_registry(cfg, client)
        per_source = await _gather_fetches(registry)

    empty = [name for name, source_items in per_source if not source_items]
    if empty:
        logger.info("本轮无条目的源 %d 个(失败或空 feed):%s", len(empty), ", ".join(empty[:20]))

    items: list[ContentItem] = []
    for _name, source_items in per_source:
        if dedup_store is not None and source_items:
            unprocessed = set(dedup_store.batch_unprocessed([it.id for it in source_items]))
            source_items = [it for it in source_items if it.id in unprocessed]
        items.extend(source_items[: cfg.queue.max_per_source])
    return items


def _build_ai_client(cfg: Config) -> AIClient:
    """构造 AIClient:OPENAI_MODEL / OPENAI_BASE_URL 环境变量覆盖配置。"""
    ai = cfg.ai.model_copy(
        update={
            "model": os.environ.get("OPENAI_MODEL") or cfg.ai.model,
            "base_url": cfg.ai.base_url or os.environ.get("OPENAI_BASE_URL"),
        }
    )
    return AIClient(ai)


def _build_selector(cfg: Config, registry: CategoryRegistry, client: AIClient, max_age_days: int) -> ContentSelector:
    """构造 Tier2 选取器:时效硬截止与阅读预算都来自配置。"""
    return ContentSelector(
        registry,
        client=client,
        max_age_days=max_age_days,
        daily_limit=cfg.digest.daily_limit,
        max_per_source=cfg.digest.max_per_source,
    )


def run_check_config(project_dir: Path | None, config_path: str | None = None) -> int:
    """--check-config:加载配置,输出分类树、阅读预算与源数量,返回退出码。"""
    cfg = _load(project_dir, config_path)
    if cfg is None:
        return 1

    table = Table(title="rss-reader config")
    table.add_column("Category", style="cyan")
    table.add_column("Enabled", style="green")
    table.add_column("Threshold", style="yellow")
    table.add_column("Digest Limit", style="magenta")
    table.add_column("Children", style="blue")

    for name, raw in cfg.categories.items():
        table.add_row(
            name,
            "yes" if raw.get("enabled", False) else "no",
            str(raw.get("threshold", 5.0)),
            str(raw.get("digest_limit", 5)),
            ", ".join(raw.get("children", [])) or "-",
        )

    console.print(table)
    enabled = CategoryRegistry(cfg.categories).all()
    caps = sum(cat.digest_limit for cat in enabled)
    console.print(f"\n[bold]Sources:[/bold] {len(cfg.sources)} enabled")
    console.print(
        f"[bold]Digest:[/bold] 每日 {cfg.digest.daily_limit} 条(分类上限合计 {caps}),"
        f" 单一来源 ≤ {cfg.digest.max_per_source} 条, 必读 {cfg.digest.must_read} 条"
    )
    console.print(f"[bold]Queue:[/bold] 每源每轮最多消费 {cfg.queue.max_per_source} 条")
    return 0


async def run_fetch_only(project_dir: Path | None, config_path: str | None = None) -> int:
    """--fetch-only:并发抓取所有源,输出每源条目数与总数,返回退出码。"""
    cfg = _load(project_dir, config_path)
    if cfg is None:
        return 1

    async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
        registry = _build_registry(cfg, client)
        if len(registry) == 0:
            err_console.print("[yellow]No enabled sources.[/yellow]")
            return 0
        per_source = await _gather_fetches(registry)

    table = Table(title="Fetched from feed queue")
    table.add_column("Source", style="cyan")
    table.add_column("Items", style="green", justify="right")
    total = 0
    for name, items in per_source:
        table.add_row(name, str(len(items)))
        total += len(items)
    table.add_row("[bold]Total[/bold]", f"[bold]{total}[/bold]")
    console.print(table)
    return 0


async def run_classify_only(
    project_dir: Path | None, limit: int | None, config_path: str | None = None
) -> int:
    """--classify-only:抓取 → Tier1 分类+打分,输出结果表格。"""
    cfg = _load(project_dir, config_path)
    if cfg is None:
        return 1

    items = await _fetch_queue(cfg, dedup_store=None)
    if not items:
        err_console.print("[yellow]No items fetched.[/yellow]")
        return 0
    if limit:
        items = items[:limit]

    registry = CategoryRegistry(cfg.categories)
    classifier = ContentClassifier(_build_ai_client(cfg), registry)

    err_console.print(f"[bold]Classifying {len(items)} items...[/bold]")
    items = await classifier.classify_batch(items)

    table = Table(title=f"Tier 1 Classification ({len(items)} items)")
    table.add_column("Title", style="cyan", max_width=40)
    table.add_column("Category", style="blue")
    table.add_column("Score", style="yellow", justify="right")
    table.add_column("Summary", style="green", max_width=50)
    for item in items:
        analysis = item.processing.analysis if item.processing and item.processing.analysis else None
        table.add_row(
            item.title[:40],
            analysis.category_path if analysis else "-",
            f"{analysis.score:.1f}" if analysis else "-",
            (analysis.summary[:50] if analysis and analysis.summary else "-"),
        )
    console.print(table)
    return 0


async def run_select_only(
    project_dir: Path | None, limit: int | None, config_path: str | None = None
) -> int:
    """--select-only:抓取 → Tier1 分类+打分 → Tier2 选取+去重,输出精选结果表格。"""
    cfg = _load(project_dir, config_path)
    if cfg is None:
        return 1

    items = await _fetch_queue(cfg, dedup_store=None)
    if not items:
        err_console.print("[yellow]No items fetched.[/yellow]")
        return 0
    if limit:
        items = items[:limit]

    registry = CategoryRegistry(cfg.categories)
    client = _build_ai_client(cfg)
    classifier = ContentClassifier(client, registry)
    selector = _build_selector(cfg, registry, client, cfg.freshness.max_age_days)

    err_console.print(f"[bold]Classifying {len(items)} items...[/bold]")
    items = await classifier.classify_batch(items)

    err_console.print(f"[bold]Selecting from {len(items)} classified items...[/bold]")
    selected = await selector.select(items, use_llm_dedup=True)
    must_ids = {item.id for item in pick_must_read(selected, cfg.digest.must_read)}

    table = Table(title=f"Tier 2 Selection ({len(selected)} items)")
    table.add_column("Must", style="magenta")
    table.add_column("Category", style="blue", max_width=25)
    table.add_column("Title", style="cyan", max_width=40)
    table.add_column("Score", style="yellow", justify="right")
    table.add_column("Summary", style="green", max_width=40)
    def _category_of(it: ContentItem) -> str:
        return it.processing.analysis.category_path if it.processing and it.processing.analysis else ""

    for item in sorted(selected, key=_category_of):
        analysis = item.processing.analysis if item.processing and item.processing.analysis else None
        table.add_row(
            "★" if item.id in must_ids else "",
            analysis.category_path if analysis else "-",
            item.title[:40],
            f"{analysis.score:.1f}" if analysis else "-",
            (analysis.summary[:40] if analysis and analysis.summary else "-"),
        )
    console.print(table)
    console.print(f"\n[bold]Selected:[/bold] {len(selected)} / {len(items)} items")
    return 0


async def run_pipeline(
    project_dir: Path | None,
    no_publish: bool,
    limit: int | None,
    config_path: str | None = None,
    date: datetime | None = None,
    until: datetime | None = None,
) -> int:
    """完整 pipeline:消费队列 → Tier1 分类+打分+摘要 → Tier2 选取+去重 → 渲染日报 → 落盘 + 发布。

    每源消费未处理条目的前 queue.max_per_source 条,处理后标记(消费位点),
    超限条目下次运行继续。--no-publish 跳过发布,仅落盘到 data/summaries/。
    date 非 None 时进入回填模式:用指定日期命名输出,跳过 dedup 过滤与标记
    (处理当前 feed 全部条目,不推进消费位点,避免抢走正常运行的条目)。
    date 与 until 同给时为区间回填:渲染一篇区间合刊——时效基准取区间终点,
    Tier2 时效硬截止放宽到覆盖整个区间,产出文件名沿用终点日期。
    """
    cfg = _load(project_dir, config_path)
    if cfg is None:
        return 1

    # 区间合刊的标题串(单日回填与正常运行都是 None,标题走单日日期)
    period = f"{date:%Y-%m-%d} ~ {until:%Y-%m-%d}" if until is not None else None

    # 回填模式不过滤 dedup,正常模式过滤已消费条目
    dedup_store = None if date is not None else _dedup_store(project_dir)
    try:
        items = await _fetch_queue(cfg, dedup_store)
    finally:
        if dedup_store is not None:
            dedup_store.close()
    if not items:
        err_console.print("[yellow]No items fetched.[/yellow]")
        return 0

    if limit:
        # 仅用于限制处理量(避免完整 pipeline 跑过多),默认不截断
        items = items[:limit]

    registry = CategoryRegistry(cfg.categories)
    client = _build_ai_client(cfg)
    classifier = ContentClassifier(client, registry)
    # 时效硬截止:区间回填放宽到覆盖整个区间,否则区间早段的条目会被 7 天窗口误杀
    max_age_days = cfg.freshness.max_age_days
    if until is not None and date is not None:
        max_age_days = max(max_age_days, (until - date).days + 1)
    selector = _build_selector(cfg, registry, client, max_age_days)

    # 时效基准与出刊日期:区间回填用区间终点,单日回填用回填日期,正常运行用当前北京时间(与 daily.yml 一致)
    now = until or date or datetime.now(_BJ_TZ)

    # Tier 1: 分类 + 打分 + 摘要
    err_console.print(f"[bold]Tier 1: Classifying {len(items)} items...[/bold]")
    items = await classifier.classify_batch(items, now=now)

    # Tier 2: 选取 + 去重
    err_console.print(f"[bold]Tier 2: Selecting from {len(items)} items...[/bold]")
    selected = await selector.select(items, use_llm_dedup=True, now=now)
    err_console.print(f"[bold]Tier 2 selected {len(selected)} items.[/bold]")

    if not selected:
        if date is None:
            _mark_processed(project_dir, items)
        err_console.print("[yellow]No items selected after Tier 2.[/yellow]")
        return 0

    # 渲染中文日报(now 已含回填日期语义;区间回填标题走合刊串)
    err_console.print("[bold]Rendering daily briefing...[/bold]")
    content = render_markdown(
        selected,
        date=now,
        period=period,
        category_labels={cat.name: cat.display_name for cat in registry.all()},
        must_read=pick_must_read(selected, cfg.digest.must_read),
    )

    # 落盘
    summaries_dir = _root(project_dir) / "data" / "summaries"
    SummaryStore(summaries_dir).save(content=content, date=now)
    err_console.print(f"[green]Saved summaries to {summaries_dir}[/green]")

    # 发布
    if not no_publish:
        await _publish(cfg, project_dir, content, now)
    else:
        err_console.print("[yellow]Skipping publish (--no-publish).[/yellow]")

    # 跨轮去重:回填模式不标记(不抢正常运行的消费位点)
    if date is None:
        _mark_processed(project_dir, items)

    console.print("\n[bold green]Pipeline complete.[/bold green]")
    console.print(f"  Fetched: {len(items)} items")
    console.print(f"  Selected: {len(selected)} items")
    console.print(f"  Published: {'skipped' if no_publish else 'pages + webhook'}")
    return 0


def _dedup_store(project_dir: Path | None) -> DedupStore:
    """构造 DedupStore:project_dir/data/dedup.db。"""
    return DedupStore(_root(project_dir) / "data" / "dedup.db")


def _mark_processed(project_dir: Path | None, items: list[ContentItem]) -> None:
    """推进消费位点:只有 Tier1 成功产出分析的条目才标记,失败的留待下次运行重试。"""
    done = [
        it.id
        for it in items
        if it.processing and it.processing.analysis and not it.processing.analysis.failed
    ]
    if not done:
        return
    with _dedup_store(project_dir) as store:
        store.mark_processed(done)


async def _publish(cfg: Config, project_dir: Path | None, content: str, date: datetime) -> None:
    """发布简报:GitHub Pages + Webhook。date 控制文件名与 front matter 日期。"""
    # GitHub Pages 发布
    if cfg.outputs.github_pages:
        posts_dir = _root(project_dir) / "docs" / "_posts"
        GitHubPagesPublisher(posts_dir).publish(content=content, date=date)
        err_console.print(f"[green]Published to GitHub Pages: {posts_dir}[/green]")

    # Webhook 发布
    if cfg.outputs.webhook:
        results = await WebhookPublisher(cfg.outputs.webhook).publish(
            content=content[:2000],  # 截断避免过长
        )
        success_count = sum(1 for ok, _ in results if ok)
        err_console.print(f"[green]Webhook: {success_count}/{len(results)} succeeded[/green]")
