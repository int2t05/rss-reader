/* rss-reader 轻量交互：深浅主题切换、已读状态持久化、关键词与未读筛选 */
(() => {
  const THEME_KEY = 'rss-reader-theme';
  const root = document.documentElement;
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

  const dayKey = document.body.dataset.briefingDay;
  const items = Array.from(document.querySelectorAll('[data-brief-item]'));
  const sections = Array.from(document.querySelectorAll('[data-category-section]'));
  const progressEl = document.querySelector('[data-read-progress]');
  const searchInput = document.querySelector('[data-brief-search]');
  const unreadBtn = document.querySelector('[data-unread-only]');
  const emptyEl = document.querySelector('[data-filter-empty]');

  if (!dayKey || items.length === 0) return;

  const STORAGE_KEY = `rss-reader-read:${dayKey}`;
  let readSet = new Set();
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || '[]');
    if (Array.isArray(saved)) readSet = new Set(saved);
  } catch {
    readSet = new Set();
  }

  const persist = () => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(Array.from(readSet)));
    } catch {
      /* 忽略存储受限环境 */
    }
  };

  let hideRead = false;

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
      const show = textOk && (!hideRead || !isRead);
      item.classList.toggle('is-hidden', !show);
      if (show) visibleTotal += 1;
    }

    for (const sec of sections) {
      const hasVisible = sec.querySelector('[data-brief-item]:not(.is-hidden)') !== null;
      sec.classList.toggle('is-hidden', !hasVisible);
    }

    if (progressEl) {
      progressEl.textContent = `已读 ${readCount} / ${items.length}`;
    }
    if (emptyEl) {
      emptyEl.classList.toggle('is-hidden', visibleTotal > 0);
    }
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
  if (unreadBtn) {
    unreadBtn.addEventListener('click', () => {
      hideRead = !hideRead;
      unreadBtn.classList.toggle('is-active', hideRead);
      unreadBtn.setAttribute('aria-pressed', hideRead ? 'true' : 'false');
      refreshView();
    });
  }

  refreshView();
})();
