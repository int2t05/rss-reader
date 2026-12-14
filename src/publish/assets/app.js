/* rss-reader 阅读交互：主题切换、已读状态、筛选（关键词 / 未读 / 必读 / 研究相关）、目录高亮 */
(() => {
  const THEME_KEY = 'rss-reader-theme';
  const root = document.documentElement;

  // ── 主题切换 ──
  const toggleBtn = document.querySelector('[data-theme-toggle]');
  if (toggleBtn) {
    const syncLabel = (theme) => {
      const label = theme === 'dark' ? '切换到浅色模式' : '切换到深色模式';
      toggleBtn.setAttribute('aria-label', label);
      toggleBtn.setAttribute('title', label);
    };
    syncLabel(root.dataset.theme || 'light');
    toggleBtn.addEventListener('click', () => {
      const next = root.dataset.theme === 'dark' ? 'light' : 'dark';
      localStorage.setItem(THEME_KEY, next);
      root.dataset.theme = next;
      syncLabel(next);
    });
  }

  // ── 已读状态：按日期分键存储条目 ID ──
  const readKey = (day) => `rss-reader-read:${day}`;
  const loadRead = (day) => {
    try {
      const saved = JSON.parse(localStorage.getItem(readKey(day)) || '[]');
      return new Set(Array.isArray(saved) ? saved : []);
    } catch {
      return new Set();
    }
  };
  const saveRead = (day, readSet) => {
    try {
      localStorage.setItem(readKey(day), JSON.stringify(Array.from(readSet)));
    } catch {
      /* 忽略存储受限环境 */
    }
  };

  // ── 日历归档：整期已读的日子变色 ──
  const chips = Array.from(document.querySelectorAll('[data-day-chip]'));
  if (chips.length) {
    let readDays = 0;
    for (const chip of chips) {
      const count = Number(chip.dataset.count) || 0;
      if (count > 0 && loadRead(chip.dataset.day).size >= count) {
        chip.classList.add('is-read');
        readDays += 1;
      }
    }
    const totalEl = document.querySelector('[data-read-total]');
    if (totalEl) {
      totalEl.textContent = ` · 已读 ${readDays} 期`;
      totalEl.hidden = false;
    }
  }

  // ── 简报页 ──
  const dayKey = document.body.dataset.briefingDay;
  const items = Array.from(document.querySelectorAll('[data-brief-item]'));
  if (!dayKey || items.length === 0) return;

  const sections = Array.from(document.querySelectorAll('[data-category-section]'));
  const progressEl = document.querySelector('[data-read-progress]');
  const barEl = document.querySelector('[data-read-bar]');
  const searchInput = document.querySelector('[data-brief-search]');
  const filterBtns = Array.from(document.querySelectorAll('[data-filter]'));
  const readAllBtn = document.querySelector('[data-read-all]');
  const emptyEl = document.querySelector('[data-filter-empty]');

  const readSet = loadRead(dayKey);
  const persist = () => saveRead(dayKey, readSet);
  const filters = { unread: false, must: false, research: false };

  const refreshView = () => {
    const q = searchInput ? searchInput.value.trim().toLowerCase() : '';
    let readCount = 0;
    let visibleTotal = 0;

    for (const item of items) {
      const id = item.dataset.itemId || '';
      const isRead = readSet.has(id);
      if (isRead) readCount += 1;
      item.classList.toggle('is-read', isRead);
      const btn = item.querySelector('[data-read-toggle]');
      if (btn) btn.textContent = isRead ? '已读' : '标记已读';

      const textOk = !q || (item.dataset.search || '').toLowerCase().includes(q);
      const show =
        textOk &&
        (!filters.unread || !isRead) &&
        (!filters.must || item.hasAttribute('data-must')) &&
        (!filters.research || item.hasAttribute('data-research'));
      item.classList.toggle('is-hidden', !show);
      if (show) visibleTotal += 1;
    }

    for (const sec of sections) {
      const hasVisible = sec.querySelector('[data-brief-item]:not(.is-hidden)') !== null;
      sec.classList.toggle('is-hidden', !hasVisible);
    }

    if (progressEl) progressEl.textContent = `已读 ${readCount} / ${items.length}`;
    if (barEl) barEl.style.width = `${(readCount / items.length) * 100}%`;
    if (emptyEl) emptyEl.classList.toggle('is-hidden', visibleTotal > 0);
  };

  for (const item of items) {
    const id = item.dataset.itemId || '';
    const link = item.querySelector('[data-brief-link]');
    const btn = item.querySelector('[data-read-toggle]');
    if (link) {
      link.addEventListener('click', () => {
        if (!readSet.has(id)) {
          readSet.add(id);
          persist();
          refreshView();
        }
      });
    }
    if (btn) {
      btn.addEventListener('click', () => {
        if (readSet.has(id)) readSet.delete(id);
        else readSet.add(id);
        persist();
        refreshView();
      });
    }
  }

  if (searchInput) searchInput.addEventListener('input', refreshView);

  for (const btn of filterBtns) {
    btn.addEventListener('click', () => {
      const name = btn.dataset.filter;
      filters[name] = !filters[name];
      btn.classList.toggle('is-active', filters[name]);
      btn.setAttribute('aria-pressed', filters[name] ? 'true' : 'false');
      refreshView();
    });
  }

  if (readAllBtn) {
    readAllBtn.addEventListener('click', () => {
      for (const item of items) readSet.add(item.dataset.itemId || '');
      persist();
      refreshView();
    });
  }

  // ── 目录高亮：滚动时左侧目录跟随当前分节 ──
  const spyLinks = new Map(
    Array.from(document.querySelectorAll('[data-spy-link]')).map((link) => [link.dataset.spyLink, link])
  );
  if (spyLinks.size && 'IntersectionObserver' in window) {
    const visible = new Set();
    const setActive = (slug) => {
      for (const [key, link] of spyLinks) link.classList.toggle('is-active', key === slug);
    };
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) visible.add(entry.target.id);
          else visible.delete(entry.target.id);
        }
        const first = sections.find((sec) => visible.has(sec.id));
        if (first) setActive(first.id);
      },
      { rootMargin: '-84px 0px -60% 0px', threshold: 0 }
    );
    for (const sec of sections) observer.observe(sec);
  }

  refreshView();

  /* 左右侧栏拖拽拉升宽度（双击恢复默认） */
  const setupRailResize = (railEl, cssVar, storageKey, defaultWidth, isLeft) => {
    if (!railEl) return;
    const rootEl = document.documentElement;
    try {
      const saved = Number(localStorage.getItem(storageKey) || '');
      if (saved >= 140 && saved <= 380) rootEl.style.setProperty(cssVar, `${saved}px`);
    } catch { /* ignore */ }
    const handle = document.createElement('div');
    handle.className = 'rail-resizer';
    handle.title = '拖动调整侧栏宽度（双击恢复默认）';
    railEl.appendChild(handle);
    handle.addEventListener('dblclick', () => {
      rootEl.style.setProperty(cssVar, `${defaultWidth}px`);
      try { localStorage.setItem(storageKey, String(defaultWidth)); } catch { /* ignore */ }
    });
    handle.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      const startX = e.clientX;
      const startW = railEl.getBoundingClientRect().width;
      handle.classList.add('is-resizing');
      document.body.classList.add('is-resizing-rail');
      const onMove = (ev) => {
        const delta = isLeft ? (ev.clientX - startX) : (startX - ev.clientX);
        const next = Math.round(Math.min(380, Math.max(140, startW + delta)));
        rootEl.style.setProperty(cssVar, `${next}px`);
      };
      const onUp = () => {
        handle.classList.remove('is-resizing');
        document.body.classList.remove('is-resizing-rail');
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', onUp);
        const current = Math.round(railEl.getBoundingClientRect().width);
        try { localStorage.setItem(storageKey, String(current)); } catch { /* ignore */ }
      };
      window.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', onUp);
    });
  };
  setupRailResize(document.querySelector('.sidebar:not(.sidebar--archive)'), '--rail-left', 'rr-rail-left', 184, true);
  setupRailResize(document.querySelector('.sidebar--archive'), '--rail-right', 'rr-rail-right', 184, false);
})();
