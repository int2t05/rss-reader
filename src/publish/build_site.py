"""把 docs/_posts/*.md 渲染为纯静态 HTML 站点。

简报 Markdown 由 src/render/markdown.py 生成,这里按同一格式解析:
`## 分类 {#slug}` 分节,`### [标题](url)` + `*分类 X · 来源 Y · 发布于 M月D日*` 成条。
旧版简报(无来源附注、分数/摘要/标签列表)仍可解析,条目 ID 沿用旧方案以保住已有已读标记。
"""

from __future__ import annotations

import argparse
import hashlib
import html
import re
import shutil
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from src.utils.url import normalize_url

ASSETS_DIR = Path(__file__).resolve().parent / "assets"

MUST_READ_SLUG = "must-read"
_RESEARCH_PREFIX = "研究相关："

THEME_INIT_SCRIPT = (
    "<script>(function(){try{var t=localStorage.getItem('rss-reader-theme');"
    "if(!t){t=window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';}"
    "document.documentElement.dataset.theme=t;}catch(e){document.documentElement.dataset.theme='light';}})();</script>"
)

FAVICON = (
    '<link rel="icon" href="data:image/svg+xml,'
    "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
    "%3Crect width='32' height='32' rx='7' fill='%23b45d14'/%3E"
    "%3Ccircle cx='10' cy='22' r='3' fill='%23fff'/%3E"
    "%3Cpath d='M8 14a10 10 0 0 1 10 10M8 8a16 16 0 0 1 16 16' fill='none' stroke='%23fff' "
    "stroke-width='3' stroke-linecap='round'/%3E%3C/svg%3E\">"
)

ICON_THEME = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<circle cx="12" cy="12" r="4"/>'
    '<path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41'
    'M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>'
    "</svg>"
)

_SECTION_RE = re.compile(r"^##\s+(.+?)(?:\s*\{#([a-zA-Z0-9_-]+)\})?$")
_ITEM_RE = re.compile(r"^###\s+(.+)$")
_LINK_RE = re.compile(r"^\[(.+)\]\(([^)]+)\)$")
_META_RE = re.compile(r"^\*(.+)\*$")
_HANDLE_RE = re.compile(r"\s*\(@([\w.-]+)\)$")
_ESCAPE_RE = re.compile(r"\\([\\*()\[\]])")


@dataclass
class BriefingItem:
    item_id: str
    title: str
    url: str | None
    host: str = ""
    source: str = ""  # 来源名
    handle: str = ""  # X 账号
    category: str = ""  # 所属分类(仅必读条目带)
    published: str = ""
    summary: str = ""  # 仅旧版简报有正文摘要
    research: bool = False  # 标题带「研究相关：」前缀


@dataclass
class CategorySection:
    slug: str
    name: str
    items: list[BriefingItem] = field(default_factory=list)


@dataclass
class BriefingPost:
    day: str
    title: str
    permalink_rel: str
    sections: list[CategorySection]
    legacy: bool = False  # 旧版格式:条目 ID 沿用「日期-序号」

    @property
    def item_count(self) -> int:
        return sum(len(sec.items) for sec in self.sections)

    @property
    def must_read_count(self) -> int:
        return sum(len(sec.items) for sec in self.sections if sec.slug == MUST_READ_SLUG)

    @property
    def research_count(self) -> int:
        return sum(1 for sec in self.sections for item in sec.items if item.research)


def _esc(value: str) -> str:
    return html.escape(str(value), quote=True)


def _unescape(text: str) -> str:
    """还原 Markdown 渲染时做的转义(HTML 实体与反斜杠)。"""
    return _ESCAPE_RE.sub(r"\1", html.unescape(text))


def _safe_url(url: str | None) -> str | None:
    if not url:
        return None
    parsed = urlparse(url.strip())
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return parsed.geturl()
    return None


def _host_of(url: str | None) -> str:
    if not url:
        return ""
    return urlparse(url).netloc.removeprefix("www.")


def _strip_front_matter(text: str) -> str:
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[2].lstrip("\r\n")
    return text


def _apply_meta(item: BriefingItem, text: str) -> None:
    """解析条目附注行:分类 / 来源(可带 @账号)/ 发布日期,按「 · 」分隔。"""
    for raw_part in text.split(" · "):
        part = _unescape(raw_part.strip())
        if part.startswith("分类 "):
            item.category = part[3:]
        elif part.startswith("来源 "):
            source = part[3:]
            handle_match = _HANDLE_RE.search(source)
            if handle_match:
                item.source, item.handle = source[: handle_match.start()], handle_match.group(1)
            else:
                item.source = source
        elif part.startswith("发布于"):
            item.published = part


def parse_briefing_post(path: Path) -> BriefingPost:
    """解析单篇 docs/_posts/YYYY-MM-DD-daily-briefing.md。"""
    m_day = re.match(r"^(\d{4})-(\d{2})-(\d{2})-(.+)$", path.stem)
    if m_day:
        year, month, dd, slug = m_day.groups()
        day = f"{year}-{month}-{dd}"
        permalink_rel = f"posts/{year}/{month}/{dd}/{slug}/index.html"
    else:
        day = path.stem
        permalink_rel = f"posts/{path.stem}/index.html"

    body = _strip_front_matter(path.read_text(encoding="utf-8"))
    h1 = re.search(r"(?m)^#\s+(.+)$", body)
    title = h1.group(1).strip() if h1 else f"每日简报 · {day}"

    sections: list[CategorySection] = []
    current_sec: CategorySection | None = None
    current_item: BriefingItem | None = None
    item_seq = 0

    for raw in body.splitlines():
        line = raw.strip()
        if not line or line.startswith("# ") or line.startswith("**"):
            continue

        sec_match = _SECTION_RE.match(line)
        if sec_match:
            sec_name = sec_match.group(1).strip()
            sec_slug = sec_match.group(2) or f"sec-{len(sections) + 1}"
            current_sec = CategorySection(slug=sec_slug, name=sec_name)
            sections.append(current_sec)
            current_item = None
            continue

        item_match = _ITEM_RE.match(line)
        if item_match:
            if current_sec is None:
                current_sec = CategorySection(slug="briefing", name="今日精选")
                sections.append(current_sec)
            item_seq += 1
            raw_head = item_match.group(1).strip()
            link_match = _LINK_RE.match(raw_head)
            if link_match:
                item_title = _unescape(link_match.group(1).strip())
                item_url = _safe_url(link_match.group(2))
            else:
                item_title = _unescape(raw_head)
                item_url = None
            research = item_title.startswith(_RESEARCH_PREFIX)
            if research:
                item_title = item_title[len(_RESEARCH_PREFIX) :].lstrip()
            current_item = BriefingItem(
                item_id=f"{day}-{item_seq}",
                title=item_title,
                url=item_url,
                host=_host_of(item_url),
                research=research,
            )
            current_sec.items.append(current_item)
            continue

        if current_item is None:
            continue
        meta_match = _META_RE.match(line)
        if meta_match:
            _apply_meta(current_item, meta_match.group(1))
        elif line.startswith("- **摘要"):
            current_item.summary = _unescape(line.split(":", 1)[-1].strip())
        elif line.startswith("- **"):
            continue  # 旧版的分数/标签行,不进阅读面
        elif not line.startswith("---") and not current_item.summary:
            # 兼容更早版本的正文摘要行
            current_item.summary = _unescape(re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line))

    legacy = not any(item.source for sec in sections for item in sec.items)
    if not legacy:
        # 新版:条目 ID 取规范化 URL 的哈希,重排或重建后已读标记仍然对得上
        for sec in sections:
            for item in sec.items:
                if item.url:
                    item.item_id = hashlib.sha1(normalize_url(item.url).encode("utf-8")).hexdigest()[:12]

    return BriefingPost(
        day=day,
        title=title,
        permalink_rel=permalink_rel,
        sections=sections,
        legacy=legacy,
    )


def _page_shell(
    title: str,
    description: str,
    body_html: str,
    *,
    prefix: str,
    active_nav: str,
    day_attr: str = "",
) -> str:
    daily_cls = "nav-link is-active" if active_nav == "daily" else "nav-link"
    cal_cls = "nav-link is-active" if active_nav == "calendar" else "nav-link"
    data_day = f' data-briefing-day="{_esc(day_attr)}"' if day_attr else ""
    return f"""<!DOCTYPE html>
<html lang="zh-CN" data-theme="light">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{_esc(title)}</title>
  <meta name="description" content="{_esc(description)}">
  {FAVICON}
  {THEME_INIT_SCRIPT}
  <link rel="stylesheet" href="{prefix}assets/tokens.css">
  <link rel="stylesheet" href="{prefix}assets/site.css">
</head>
<body{data_day}>
  <div class="brand-bar" aria-hidden="true"></div>
  <header class="site-header">
    <div class="header-inner">
      <a class="brand-link" href="{prefix}index.html">rss-reader<span class="brand-sub"> · 每日简报</span></a>
      <nav class="site-nav" aria-label="主导航">
        <a class="{daily_cls}" href="{prefix}index.html">最新简报</a>
        <a class="{cal_cls}" href="{prefix}calendar.html">日历归档</a>
        <button class="theme-toggle" type="button" data-theme-toggle aria-label="切换主题" title="切换主题">
          {ICON_THEME}
        </button>
      </nav>
    </div>
  </header>
  {body_html}
  <footer class="site-footer">
    <span>rss-reader · 个人信息聚合与 AI 中文简报</span>
    <span>纯静态生成</span>
  </footer>
  <script src="{prefix}assets/app.js" defer></script>
</body>
</html>
"""


def _render_item(item: BriefingItem, sec: CategorySection, rank: int | None) -> str:
    """渲染单条:标题链接 + 附注(分类/研究相关/来源/账号/域名/日期)+ 已读按钮。"""
    if item.url:
        head_html = (
            f'<a class="brief-headline" data-brief-link href="{_esc(item.url)}" '
            f'target="_blank" rel="noopener noreferrer">{_esc(item.title)}</a>'
        )
    else:
        head_html = f'<span class="brief-headline">{_esc(item.title)}</span>'
    summary_html = f'<p class="brief-summary">{_esc(item.summary)}</p>' if item.summary else ""

    tags = []
    if item.category:
        tags.append(f'<span class="tag tag--category">{_esc(item.category)}</span>')
    if item.research:
        tags.append('<span class="tag tag--research">研究相关</span>')

    info = []
    if item.source:
        info.append(f'<span class="brief-source">{_esc(item.source)}</span>')
    if item.handle:
        info.append(
            '<span class="brief-handle">'
            f'<span class="x-mark" aria-hidden="true">X</span>@{_esc(item.handle)}</span>'
        )
    if item.host:
        info.append(f'<span class="brief-host">{_esc(item.host)}</span>')
    if item.published:
        info.append(f'<span class="brief-date">{_esc(item.published)}</span>')
    info_html = f'<span class="brief-info">{" · ".join(info)}</span>' if info else ""
    meta_html = f'<div class="brief-meta">{"".join(tags)}{info_html}</div>' if tags or info else ""

    rank_html = f'<span class="must-rank" aria-hidden="true">{rank:02d}</span>' if rank else ""
    search_key = _esc(
        f"{item.title} {item.summary} {item.source} {item.handle} {item.host} {sec.name} {item.category}"
    )
    flags = ""
    if sec.slug == MUST_READ_SLUG:
        flags += " data-must"
    if item.research:
        flags += " data-research"
    return (
        f'<li class="brief-item" data-brief-item data-item-id="{_esc(item.item_id)}"{flags} '
        f'data-search="{search_key}">'
        f'{rank_html}<div class="brief-main">{head_html}{summary_html}{meta_html}</div>'
        '<button class="read-btn" type="button" data-read-toggle>标记已读</button>'
        "</li>"
    )


def _render_section(sec: CategorySection) -> str:
    """渲染一个分节:必读节带序号与强调样式,其余为普通分类卡片。"""
    is_must = sec.slug == MUST_READ_SLUG
    rows = "".join(
        _render_item(item, sec, rank if is_must else None)
        for rank, item in enumerate(sec.items, 1)
    )
    cls = "category-section category-section--must" if is_must else "category-section"
    return (
        f'<section class="{cls}" id="{_esc(sec.slug)}" data-category-section>'
        f'<div class="category-head"><h2 class="category-title">{_esc(sec.name)}</h2>'
        f'<span class="category-badge">{len(sec.items)} 条</span></div>'
        f'<ul class="brief-list">{rows}</ul>'
        "</section>"
    )


def render_briefing_html(post: BriefingPost, posts: list[BriefingPost], *, prefix: str, is_home: bool) -> str:
    """渲染简报页:左目录 / 中正文(必读 + 分类)/ 右近期归档。"""
    toc_items = "".join(
        f'<li><a class="side-link" href="#{_esc(sec.slug)}" data-spy-link="{_esc(sec.slug)}">'
        f'<span>{_esc(sec.name)}</span><span class="side-count">{len(sec.items)}</span></a></li>'
        for sec in post.sections
    )
    toc_sidebar = (
        '<aside class="sidebar" aria-label="本期分类">'
        '<div class="sidebar-label">本期分类</div>'
        f'<ul class="side-list">{toc_items}</ul>'
        "</aside>"
    )

    recent_items = "".join(
        f'<li><a class="side-link side-link--mono{" is-active" if p.day == post.day else ""}" '
        f'href="{prefix}{_esc(p.permalink_rel)}">'
        f'<span>{_esc(p.day)}</span><span class="side-count">{p.item_count}</span></a></li>'
        for p in posts[:14]
    )
    archive_sidebar = (
        '<aside class="sidebar sidebar--archive" aria-label="近期归档">'
        '<div class="sidebar-label">近期简报</div>'
        f'<ul class="side-list">{recent_items}</ul>'
        "</aside>"
    )

    kicker = "最新简报" if is_home else "每日简报"
    total = post.item_count
    head = (
        '<header class="page-head">'
        f'<div class="page-kicker">{kicker}</div>'
        f'<h1 class="page-title">{_esc(post.title)}</h1>'
        '<div class="page-meta">'
        f"<span>本期精选 {total} 条</span>"
        f'<span class="read-progress" data-read-progress>已读 0 / {total}</span>'
        "</div>"
        '<div class="progress-track" aria-hidden="true"><span class="progress-fill" data-read-bar></span></div>'
        "</header>"
    )

    if total == 0:
        main = (
            '<main class="main-column">'
            f"{head}"
            '<div class="empty-state"><p class="empty-state-title">今天没有精选内容</p>'
            '<p class="empty-state-desc">定时任务跑完后会在这里显示新一期简报。</p></div>'
            "</main>"
        )
    else:
        pills = [
            '<button class="pill-btn" type="button" data-filter="unread" aria-pressed="false">仅看未读</button>'
        ]
        if post.must_read_count:
            pills.append(
                '<button class="pill-btn" type="button" data-filter="must" aria-pressed="false">只看必读</button>'
            )
        if post.research_count:
            pills.append(
                '<button class="pill-btn" type="button" data-filter="research" aria-pressed="false">'
                f"研究相关 {post.research_count}</button>"
            )
        toolbar = (
            '<div class="toolbar"><div class="toolbar-filters">'
            '<input class="search-input" type="search" data-brief-search '
            'placeholder="搜索标题、来源或分类…" aria-label="筛选简报">'
            f'{"".join(pills)}'
            "</div>"
            '<button class="text-btn" type="button" data-read-all>全部标为已读</button>'
            "</div>"
        )
        sections_html = "".join(_render_section(sec) for sec in post.sections)
        main = (
            '<main class="main-column">'
            f"{head}{toolbar}"
            f'<div class="sections-stack">{sections_html}</div>'
            '<div class="empty-state is-hidden" data-filter-empty>'
            '<p class="empty-state-title">没有匹配的简报条目</p>'
            '<p class="empty-state-desc">尝试清空关键词或关闭筛选条件。</p>'
            "</div>"
            "</main>"
        )

    body = f'<div class="page-shell">{toc_sidebar}{main}{archive_sidebar}</div>'
    page_title = "rss-reader · 每日简报" if is_home else f"{post.title} · rss-reader"
    return _page_shell(
        page_title,
        f"{post.title}，共 {total} 条精选简报。",
        body,
        prefix=prefix,
        active_nav="daily",
        day_attr=post.day,
    )


def render_calendar_html(posts: list[BriefingPost]) -> str:
    """渲染日历归档页:按月分卡,每天一个 chip(整期已读时变灰)。"""
    grouped: dict[str, list[BriefingPost]] = defaultdict(list)
    for p in posts:
        grouped[p.day[:7]].append(p)

    cards = []
    for month in sorted(grouped, reverse=True):
        chips = "".join(
            f'<a class="day-chip" href="./{_esc(p.permalink_rel)}" data-day-chip '
            f'data-day="{_esc(p.day)}" data-count="{p.item_count}">'
            f'<span>{_esc(p.day[8:])}日</span><span class="day-chip-count">{p.item_count}</span></a>'
            for p in grouped[month]
        )
        cards.append(
            '<section class="month-card">'
            f'<h2 class="month-title">{_esc(month)}</h2>'
            f'<div class="month-days">{chips}</div>'
            "</section>"
        )

    body = (
        '<div class="page-shell page-shell--single"><main class="main-column">'
        '<header class="page-head">'
        '<div class="page-kicker">历史存档</div>'
        '<h1 class="page-title">日历归档</h1>'
        f'<p class="page-meta">累计归档 {len(posts)} 期每日简报<span data-read-total hidden></span></p>'
        "</header>"
        f'<div class="calendar-months">{"".join(cards)}</div>'
        "</main></div>"
    )
    return _page_shell(
        "日历归档 · rss-reader",
        "rss-reader 历史每日简报日历归档",
        body,
        prefix="./",
        active_nav="calendar",
    )


def build_site(docs_dir: Path | str = "docs", out_dir: Path | str | None = None) -> Path:
    """将 docs/_posts/*.md 构建为纯静态站点至 docs/_site/。"""
    docs_path = Path(docs_dir)
    dist_path = Path(out_dir) if out_dir else docs_path / "_site"
    posts_dir = docs_path / "_posts"

    md_files = sorted(posts_dir.glob("*.md"), key=lambda p: p.name, reverse=True) if posts_dir.exists() else []
    posts = [parse_briefing_post(p) for p in md_files]

    if dist_path.exists():
        shutil.rmtree(dist_path)
    (dist_path / "assets").mkdir(parents=True, exist_ok=True)

    for fname in ("tokens.css", "site.css", "app.js"):
        shutil.copy2(ASSETS_DIR / fname, dist_path / "assets" / fname)
    robots = docs_path / "robots.txt"
    if robots.exists():
        shutil.copy2(robots, dist_path / "robots.txt")
    (dist_path / ".nojekyll").write_text("", encoding="utf-8")

    for post in posts:
        target = dist_path / post.permalink_rel
        target.parent.mkdir(parents=True, exist_ok=True)
        depth = len(Path(post.permalink_rel).parts) - 1
        prefix = "../" * depth
        target.write_text(
            render_briefing_html(post, posts, prefix=prefix, is_home=False),
            encoding="utf-8",
            newline="\n",
        )

    if posts:
        home_html = render_briefing_html(posts[0], posts, prefix="./", is_home=True)
    else:
        empty = (
            '<div class="page-shell page-shell--single"><main class="main-column">'
            '<div class="empty-state"><p class="empty-state-title">尚无已归档简报</p>'
            '<p class="empty-state-desc">每日定时任务完成后将在此展示。</p></div>'
            "</main></div>"
        )
        home_html = _page_shell("rss-reader · 每日简报", "每日 RSS 摘要日报", empty, prefix="./", active_nav="daily")

    (dist_path / "index.html").write_text(home_html, encoding="utf-8", newline="\n")
    (dist_path / "calendar.html").write_text(render_calendar_html(posts), encoding="utf-8", newline="\n")
    return dist_path


def main() -> None:
    parser = argparse.ArgumentParser(description="构建 rss-reader 纯静态站点")
    parser.add_argument("--docs-dir", default="docs", help="文档目录（含 _posts/）")
    parser.add_argument("--out-dir", default=None, help="输出目录（默认 docs/_site）")
    args = parser.parse_args()
    out = build_site(args.docs_dir, args.out_dir)
    print(f"Static site built: {out}")


if __name__ == "__main__":
    main()
