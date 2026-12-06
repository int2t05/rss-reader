"""将 docs/_posts/*.md 渲染为纯静态 HTML 站点（替代 Jekyll / Chirpy）。"""

from __future__ import annotations

import argparse
import html
import re
import shutil
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

ASSETS_DIR = Path(__file__).resolve().parent / "assets"

THEME_INIT_SCRIPT = (
    "<script>(function(){try{var t=localStorage.getItem('rss-reader-theme');"
    "if(!t){t=window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';}"
    "document.documentElement.dataset.theme=t;}catch(e){document.documentElement.dataset.theme='light';}})();</script>"
)

ICON_THEME = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<circle cx="12" cy="12" r="4"/>'
    '<path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41'
    'M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>'
    "</svg>"
)


@dataclass
class BriefingItem:
    item_id: str
    title: str
    url: str | None
    host: str
    published: str = ""
    summary: str = ""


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

    @property
    def item_count(self) -> int:
        return sum(len(sec.items) for sec in self.sections)


def _esc(value: str) -> str:
    return html.escape(str(value), quote=True)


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
        if not line or line.startswith("# ") or line.startswith("**本期精选**"):
            continue

        sec_match = re.match(r"^##\s+(.+?)(?:\s*\{#([a-zA-Z0-9_-]+)\})?$", line)
        if sec_match:
            sec_name = sec_match.group(1).strip()
            sec_slug = sec_match.group(2) or f"sec-{len(sections) + 1}"
            current_sec = CategorySection(slug=sec_slug, name=sec_name)
            sections.append(current_sec)
            current_item = None
            continue

        item_match = re.match(r"^###\s+(.+)$", line)
        if item_match:
            if current_sec is None:
                current_sec = CategorySection(slug="briefing", name="今日精选")
                sections.append(current_sec)
            item_seq += 1
            raw_head = item_match.group(1).strip()
            link_match = re.match(r"^\[(.+)\]\(([^)]+)\)$", raw_head)
            if link_match:
                item_title = link_match.group(1).strip()
                item_url = _safe_url(link_match.group(2))
            else:
                item_title = raw_head
                item_url = None
            current_item = BriefingItem(
                item_id=f"{day}-{item_seq}",
                title=item_title,
                url=item_url,
                host=_host_of(item_url),
            )
            current_sec.items.append(current_item)
            continue

        if current_item is not None:
            pub_match = re.match(r"^\*(.+)\*$", line)
            if pub_match and ("发布" in pub_match.group(1) or "来源" in pub_match.group(1)):
                current_item.published = pub_match.group(1).strip()
            elif not line.startswith("---") and not current_item.summary:
                # 兼容旧版简报的正文摘要行
                cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
                current_item.summary = cleaned

    return BriefingPost(day=day, title=title, permalink_rel=permalink_rel, sections=sections)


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
  {THEME_INIT_SCRIPT}
  <link rel="stylesheet" href="{prefix}assets/tokens.css">
  <link rel="stylesheet" href="{prefix}assets/site.css">
</head>
<body{data_day}>
  <div class="brand-bar" aria-hidden="true"></div>
  <header class="site-header">
    <div class="header-inner">
      <a class="brand-link" href="{prefix}index.html">rss-reader · 每日简报</a>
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


def render_briefing_html(post: BriefingPost, posts: list[BriefingPost], *, prefix: str, is_home: bool) -> str:
    toc_items = "".join(
        f'<li><a class="side-link" href="#{_esc(sec.slug)}">'
        f'<span>{_esc(sec.name)}</span><span class="side-count">{len(sec.items)}</span></a></li>'
        for sec in post.sections
    )
    toc_sidebar = (
        '<aside class="sidebar" aria-label="分类目录">'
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

    sections_html = []
    for sec in post.sections:
        rows = []
        for item in sec.items:
            if item.url:
                head_html = (
                    f'<a class="brief-headline" data-brief-link href="{_esc(item.url)}" '
                    f'target="_blank" rel="noopener noreferrer">{_esc(item.title)}</a>'
                )
            else:
                head_html = f'<span class="brief-headline">{_esc(item.title)}</span>'
            summary_html = f'<p class="brief-summary">{_esc(item.summary)}</p>' if item.summary else ""
            meta_parts = []
            if item.host:
                meta_parts.append(f'<span class="brief-host">{_esc(item.host)}</span>')
            if item.published:
                meta_parts.append(f"<span>{_esc(item.published)}</span>")
            meta_html = f'<div class="brief-meta">{" · ".join(meta_parts)}</div>' if meta_parts else ""
            search_key = _esc(f"{item.title} {item.summary} {item.host} {sec.name}")
            rows.append(
                f'<li class="brief-item" data-brief-item data-item-id="{_esc(item.item_id)}" '
                f'data-search="{search_key}">'
                f'<div class="brief-main">{head_html}{summary_html}{meta_html}</div>'
                '<button class="read-btn" type="button" data-read-toggle>标记已读</button>'
                "</li>"
            )
        sections_html.append(
            f'<section class="category-section" id="{_esc(sec.slug)}" data-category-section>'
            f'<div class="category-head"><h2 class="category-title">{_esc(sec.name)}</h2>'
            f'<span class="category-badge">{len(sec.items)} 条</span></div>'
            f'<ul class="brief-list">{"".join(rows)}</ul>'
            "</section>"
        )

    kicker = "最新简报" if is_home else "每日简报"
    body = (
        '<div class="page-shell">'
        f"{toc_sidebar}"
        '<main class="main-column">'
        '<header class="page-head">'
        f'<div class="page-kicker">{kicker}</div>'
        f'<h1 class="page-title">{_esc(post.title)}</h1>'
        '<div class="page-meta">'
        f"<span>本期精选 {post.item_count} 条</span>"
        f'<span class="read-progress" data-read-progress>已读 0 / {post.item_count}</span>'
        "</div></header>"
        '<div class="toolbar"><div class="toolbar-left">'
        '<input class="search-input" type="search" data-brief-search '
        'placeholder="搜索关键词、分类或来源域名..." aria-label="筛选简报">'
        '<button class="pill-btn" type="button" data-unread-only aria-pressed="false">仅看未读</button>'
        "</div></div>"
        f'<div class="sections-stack">{"".join(sections_html)}</div>'
        '<div class="empty-state is-hidden" data-filter-empty>'
        '<p class="empty-state-title">没有匹配的简报条目</p>'
        '<p class="empty-state-desc">尝试清空关键词或关闭“仅看未读”。</p>'
        "</div>"
        "</main>"
        f"{archive_sidebar}"
        "</div>"
    )
    page_title = "rss-reader · 每日简报" if is_home else f"{post.title} · rss-reader"
    return _page_shell(
        page_title,
        f"{post.title}，共 {post.item_count} 条精选简报。",
        body,
        prefix=prefix,
        active_nav="daily",
        day_attr=post.day,
    )


def render_calendar_html(posts: list[BriefingPost]) -> str:
    grouped: dict[str, list[BriefingPost]] = defaultdict(list)
    for p in posts:
        grouped[p.day[:7]].append(p)

    cards = []
    for month in sorted(grouped, reverse=True):
        chips = "".join(
            f'<a class="day-chip" href="./{_esc(p.permalink_rel)}">'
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
        f'<p class="page-meta">累计归档 {len(posts)} 期每日简报。</p>'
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
