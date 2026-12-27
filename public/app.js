const INSPIRATION_CHANNEL_ID = 'inspirations';
    const BOOKMARKS_TAB_ID = '__bookmarks__';
    const STORAGE_KEY = 'ai_daily_bento_order_v1';
    const BOOKMARKS_STORAGE_KEY = 'ai_daily_spark_bookmarks_v1';
    const GITHUB_PAT_STORAGE_KEY = 'ai_daily_github_pat_v1';
    const FOCUS_REPO_OWNER = 'laulong007-dotcom';
    const FOCUS_REPO_NAME = 'ai-daily-dashboard';
    const FOCUS_FILE_PATH = 'public/data/focus.json';

    let channelsMap = {};
    let channelsList = [];
    let currentChannel = '';
    let allItems = [];
    let categoriesData = [];
    let activeCategory = '全部';
    let searchKeyword = '';
    let sourceChartInstance = null;
    let categoryChartInstance = null;
    let inspirationEntries = [];
    let selectedInspirationTab = '';
    let weeklyBriefData = null;
    let weeklyBriefExpanded = false;
    let focusProfileData = { projects: [], blockers: [], updatedAt: '' };
    let feedHealthData = null;
    let channelLoadSeq = 0;
    const animFrames = new WeakMap();

    function animateNumber(el, target, duration = 650) {
      if (!el) return;
      const prevId = animFrames.get(el);
      if (prevId) cancelAnimationFrame(prevId);
      const startTime = performance.now();
      function step(now) {
        const progress = Math.min((now - startTime) / duration, 1);
        const eased = 1 - Math.pow(1 - progress, 3);
        el.textContent = Math.round(eased * target);
        if (progress < 1) {
          animFrames.set(el, requestAnimationFrame(step));
        } else {
          animFrames.delete(el);
        }
      }
      animFrames.set(el, requestAnimationFrame(step));
    }

    function moveNavIndicator(btn) {
      const indicator = document.getElementById('navIndicator');
      if (!indicator) return;
      if (!btn || btn.offsetWidth === 0) {
        indicator.style.opacity = '0';
        return;
      }
      indicator.style.opacity = '1';
      indicator.style.width = `${btn.offsetWidth}px`;
      indicator.style.transform = `translateX(${btn.offsetLeft - 4}px)`;
    }

    function renderNavTabs() {
      const nav = document.getElementById('navTabs');
      nav.querySelectorAll('.nav-tab').forEach((el) => el.remove());

      const tabNames = ['全部', ...categoriesData.map((c) => c.name)];
      tabNames.forEach((name) => {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'nav-tab' + (name === activeCategory ? ' active' : '');
        btn.textContent = name;
        btn.addEventListener('click', () => {
          activeCategory = name;
          nav.querySelectorAll('.nav-tab').forEach((b) => b.classList.remove('active'));
          btn.classList.add('active');
          moveNavIndicator(btn);
          btn.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'center' });
          renderNewsList();
        });
        nav.appendChild(btn);
      });

      requestAnimationFrame(() => {
        const activeBtn = nav.querySelector('.nav-tab.active');
        moveNavIndicator(activeBtn);
      });
    }

    function bindTiltCards() {
      if (!window.matchMedia || !window.matchMedia('(hover: hover) and (pointer: fine)').matches) {
        return;
      }
      document.querySelectorAll('.tilt-card').forEach((card) => {
        card.addEventListener('mousemove', (e) => {
          const rect = card.getBoundingClientRect();
          const x = (e.clientX - rect.left) / rect.width - 0.5;
          const y = (e.clientY - rect.top) / rect.height - 0.5;
          card.style.transform = `perspective(700px) rotateX(${(-y * 6).toFixed(2)}deg) rotateY(${(x * 7).toFixed(2)}deg) translateY(-2px)`;
        });
        card.addEventListener('mouseleave', () => {
          card.style.transform = '';
        });
      });
    }

    function initSortable() {
      const grid = document.getElementById('bentoGrid');
      if (!grid) return;
      try {
        const saved = localStorage.getItem(STORAGE_KEY);
        if (saved) {
          const order = JSON.parse(saved);
          if (Array.isArray(order)) {
            order.forEach((id) => {
              const el = grid.querySelector(`[data-id="${CSS.escape(String(id))}"]`);
              if (el) grid.appendChild(el);
            });
          }
        }
      } catch (_) {}
      if (window.Sortable) {
        Sortable.create(grid, {
          animation: 220,
          handle: '.drag-hint',
          delay: 150,
          delayOnTouchOnly: true,
          ghostClass: 'sortable-ghost',
          onEnd: () => {
            try {
              const newOrder = Array.from(grid.children).map((el) => el.dataset.id);
              localStorage.setItem(STORAGE_KEY, JSON.stringify(newOrder));
            } catch (_) {}
          },
        });
      }
    }

    function syncBodyModalLock() {
      const hasOpen = Boolean(document.querySelector('.modal-backdrop.open'));
      document.documentElement.classList.toggle('modal-open', hasOpen);
      document.body.classList.toggle('modal-open', hasOpen);
    }

    const alignDonutCenterPlugin = {
      id: 'alignDonutCenter',
      afterLayout(chart) {
        const centerEl = document.querySelector('.donut-center');
        if (!centerEl || !chart.chartArea) return;
        const { left, right, top, bottom } = chart.chartArea;
        centerEl.style.left = `${(left + right) / 2}px`;
        centerEl.style.top = `${(top + bottom) / 2}px`;
      },
    };

    function renderCharts() {
      const sourceCounts = {};
      allItems.forEach((item) => {
        const key = item.source || '其他';
        sourceCounts[key] = (sourceCounts[key] || 0) + 1;
      });
      const sourceLabels = Object.keys(sourceCounts);
      const sourceValues = Object.values(sourceCounts);

      if (sourceChartInstance) sourceChartInstance.destroy();
      sourceChartInstance = new Chart(document.getElementById('sourceChart'), {
        type: 'bar',
        data: {
          labels: sourceLabels,
          datasets: [{
            label: '条数',
            data: sourceValues,
            backgroundColor: sourceValues.map((_, i) => i === 0 ? '#0F172A' : '#4ADE80'),
            hoverBackgroundColor: '#22C55E',
            borderRadius: 10,
            barPercentage: 0.56,
          }],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: {
            legend: { display: false },
            tooltip: {
              backgroundColor: '#0F172A',
              padding: 10,
              cornerRadius: 8,
            },
          },
          scales: {
            x: {
              grid: { display: false },
              ticks: { color: '#64748B', font: { size: 11, weight: '600' } },
            },
            y: {
              beginAtZero: true,
              ticks: { stepSize: 1, color: '#94A3B8', font: { size: 11 } },
              grid: { color: '#F1F5F9' },
            },
          },
        },
      });

      const catLabels = categoriesData.map((c) => c.name);
      const catValues = categoriesData.map((c) => (c.items || []).length);
      const catColors = categoriesData.map((c) => c.color || '#4ADE80');
      const hasCatData = catValues.some((v) => v > 0);

      if (categoryChartInstance) categoryChartInstance.destroy();
      categoryChartInstance = new Chart(document.getElementById('categoryChart'), {
        type: 'doughnut',
        data: {
          labels: hasCatData ? catLabels : ['暂无数据'],
          datasets: [{
            data: hasCatData ? catValues : [1],
            backgroundColor: hasCatData ? catColors : ['#E2E8F0'],
            borderWidth: 3,
            borderColor: '#FFFFFF',
            hoverOffset: hasCatData ? 6 : 0,
          }],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          cutout: '70%',
          plugins: {
            tooltip: { enabled: hasCatData },
            legend: {
              position: 'bottom',
              labels: {
                boxWidth: 10,
                boxHeight: 10,
                usePointStyle: true,
                pointStyle: 'circle',
                color: '#475569',
                font: { size: 11, weight: '600' },
              },
            },
          },
        },
        plugins: [alignDonutCenterPlugin],
      });
    }

    const modal = document.getElementById('detailModal');
    function openModal(item) {
      document.getElementById('modalDot').style.backgroundColor = item.categoryColor || '#22C55E';
      document.getElementById('modalCatName').textContent = item.category || '';
      document.getElementById('modalSource').textContent = item.source || '';
      document.getElementById('modalTitle').textContent = item.title || '';
      document.getElementById('modalSummary').textContent = item.summary || '';
      const linkEl = document.getElementById('modalLink');
      const safeUrl = isSafeHttpUrl(item.url) ? item.url.trim() : '';
      linkEl.href = safeUrl || '#';
      linkEl.hidden = !safeUrl;
      modal.classList.add('open');
      modal.setAttribute('aria-hidden', 'false');
      syncBodyModalLock();
    }
    function closeModal() {
      modal.classList.remove('open');
      modal.setAttribute('aria-hidden', 'true');
      syncBodyModalLock();
    }
    document.getElementById('modalClose').addEventListener('click', closeModal);
    modal.addEventListener('click', (e) => { if (e.target === modal) closeModal(); });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        closeModal();
        closeFocusModal();
        closeHealthModal();
      }
    });

    function renderNewsList() {
      const grid = document.getElementById('newsGrid');
      const kw = searchKeyword.trim().toLowerCase();

      const filtered = allItems.filter((item) => {
        const matchCat = activeCategory === '全部' || item.category === activeCategory;
        const matchKw = !kw ||
          String(item.title || '').toLowerCase().includes(kw) ||
          String(item.summary || '').toLowerCase().includes(kw) ||
          String(item.source || '').toLowerCase().includes(kw);
        return matchCat && matchKw;
      });

      document.getElementById('listTitle').textContent =
        activeCategory === '全部' ? '全部精选资讯' : `${activeCategory} · 资讯列表`;
      document.getElementById('resultCount').textContent = `${filtered.length} 条`;

      grid.innerHTML = '';
      if (!filtered.length) {
        const empty = document.createElement('div');
        empty.className = 'empty-state';
        empty.textContent = '没有找到匹配的资讯，试试换个关键词或切换分类。';
        grid.appendChild(empty);
        return;
      }

      filtered.forEach((item, idx) => {
        const card = document.createElement('article');
        card.className = 'news-card wake';
        card.style.animationDelay = `${Math.min(idx * 0.04, 0.4)}s`;

        const meta = document.createElement('div');
        meta.className = 'news-meta';

        const catPill = document.createElement('span');
        catPill.className = 'cat-pill';

        const catDot = document.createElement('span');
        catDot.className = 'cat-dot';
        catDot.style.backgroundColor = item.categoryColor || '#22C55E';

        const catName = document.createElement('span');
        catName.textContent = item.category || '';

        catPill.appendChild(catDot);
        catPill.appendChild(catName);

        const sourceTag = document.createElement('span');
        sourceTag.className = 'source-tag';
        sourceTag.textContent = item.source || '';

        meta.appendChild(catPill);
        meta.appendChild(sourceTag);

        const titleEl = document.createElement('h3');
        titleEl.className = 'news-title';
        titleEl.textContent = item.title || '';

        const summaryEl = document.createElement('p');
        summaryEl.className = 'news-summary';
        summaryEl.textContent = item.summary || '';

        const foot = document.createElement('span');
        foot.className = 'news-foot';
        foot.textContent = '展开详情 →';

        card.appendChild(meta);
        card.appendChild(titleEl);
        card.appendChild(summaryEl);
        card.appendChild(foot);
        card.addEventListener('click', () => openModal(item));
        grid.appendChild(card);
      });
    }

    const focusToggle = document.getElementById('focusToggle');
    focusToggle.addEventListener('click', () => {
      const isFocus = document.body.classList.toggle('focus-mode');
      focusToggle.classList.toggle('active', isFocus);
      document.getElementById('focusLabel').textContent = isFocus ? '展开看板' : '专注阅读';
    });

    document.getElementById('searchInput').addEventListener('input', (e) => {
      searchKeyword = e.target.value;
      if (currentChannel === INSPIRATION_CHANNEL_ID) {
        renderInspirationView();
      } else {
        renderNewsList();
      }
    });

    function setInspirationMode(isInspiration) {
      document.body.classList.toggle('inspiration-mode', isInspiration);
      const view = document.getElementById('inspirationView');
      if (view) view.hidden = !isInspiration;
      const searchInput = document.getElementById('searchInput');
      if (searchInput) {
        searchInput.placeholder = isInspiration ? '搜索灵感标题、启发或微实验…' : '搜索标题、摘要或信源…';
      }
      const footerEl = document.getElementById('footerText');
      if (footerEl) {
        footerEl.textContent = isInspiration
          ? '由 GitHub Actions 自动整理并推送 · 支持本地收藏与一键复制 Prompt / Markdown'
          : '由 GitHub Actions 自动整理并推送 · 拖拽卡片右上角 ⋮⋮ 可自定义布局（自动保存在本地浏览器）';
      }
    }

    function isSafeHttpUrl(url) {
      return typeof url === 'string' && /^https?:\/\//i.test(url.trim());
    }

    function loadBookmarks() {
      try {
        const raw = localStorage.getItem(BOOKMARKS_STORAGE_KEY);
        const parsed = raw ? JSON.parse(raw) : [];
        return Array.isArray(parsed) ? parsed : [];
      } catch (_) {
        return [];
      }
    }

    function saveBookmarks(list) {
      try {
        localStorage.setItem(BOOKMARKS_STORAGE_KEY, JSON.stringify(list));
      } catch (_) {}
    }

    function getSparkKey(date, spark) {
      return `${date || 'unknown'}::${spark.lens || ''}::${spark.title || ''}`;
    }

    function isBookmarked(key) {
      return loadBookmarks().some((item) => item.id === key);
    }

    function toggleBookmark(date, weekday, spark) {
      const key = getSparkKey(date, spark);
      const current = loadBookmarks();
      const exists = current.some((item) => item.id === key);
      const next = exists
        ? current.filter((item) => item.id !== key)
        : [{ id: key, date: date || '', weekday: weekday || '', savedAt: Date.now(), spark }, ...current];
      saveBookmarks(next);
      return !exists;
    }

    function buildSparkPrompt(spark, date) {
      const sourcesText = (Array.isArray(spark.sources) ? spark.sources : [])
        .map((s) => `- [${s.channel || '情报源'}] ${s.title || ''} (${s.url || ''})`)
        .join('\n');
      return [
        '我想基于这条今日灵感做一次深度展开和 15 分钟微实验，请帮我一起推进：',
        '',
        `【日期】${date || '今日'}`,
        `【思维透镜】${spark.lensLabel || '✦ 灵感'}`,
        `【灵感标题】${spark.title || ''}`,
        spark.oneLiner ? `【一句话启发】${spark.oneLiner}` : '',
        spark.insight ? `【底层逻辑】${spark.insight}` : '',
        spark.experiment ? `【15 分钟微实验】${spark.experiment}` : '',
        sourcesText ? `【触发原资讯】\n${sourcesText}` : '',
        '',
        '请先帮我把上面的 15 分钟微实验拆成 3 个可直接执行的具体步骤，并给我一个最容易落地的切入模板。',
      ].filter((line, idx, arr) => line !== '' || (idx > 0 && arr[idx - 1] !== '')).join('\n');
    }

    function buildSparkMarkdown(spark, date) {
      const sourcesLines = (Array.isArray(spark.sources) ? spark.sources : [])
        .map((s) => `- [${s.channel || '情报源'}] [${s.title || '原文'}](${s.url || ''})`)
        .join('\n');
      return [
        `### ${spark.lensLabel || '✦ 灵感'} · ${spark.title || ''}`,
        date ? `> 日期：${date}` : '',
        '',
        spark.oneLiner ? `**核心启发**：${spark.oneLiner}` : '',
        spark.insight ? `\n${spark.insight}` : '',
        spark.experiment ? `\n- **⏱ 15 分钟微实验**：${spark.experiment}` : '',
        sourcesLines ? `\n**引爆源**：\n${sourcesLines}` : '',
      ].filter(Boolean).join('\n');
    }

    async function copyTextWithFeedback(text, btn, defaultLabel) {
      let ok = false;
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(text);
          ok = true;
        }
      } catch (_) {}
      if (!ok) {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        try {
          ok = document.execCommand('copy');
        } catch (_) {}
        document.body.removeChild(ta);
      }
      if (ok) {
        btn.textContent = '已复制 ✓';
        btn.classList.add('copied');
        setTimeout(() => {
          btn.textContent = defaultLabel;
          btn.classList.remove('copied');
        }, 1600);
      }
    }

    function buildSparkCard(spark, date, weekday, idx, showDateTag) {
      const accentColor = spark.color || '#4F46E5';
      const card = document.createElement('article');
      card.className = 'spark-card wake';
      card.style.borderTopColor = accentColor;
      card.style.animationDelay = `${Math.min(idx * 0.06, 0.3)}s`;

      const head = document.createElement('div');
      head.className = 'spark-head';

      const lens = document.createElement('span');
      lens.className = 'spark-lens';
      lens.style.color = accentColor;
      lens.textContent = spark.lensLabel || '✦ 灵感';
      head.appendChild(lens);

      if (showDateTag && date) {
        const dateTag = document.createElement('span');
        dateTag.className = 'spark-date-tag';
        dateTag.textContent = `${date} ${weekday || ''}`.trim();
        head.appendChild(dateTag);
      }
      card.appendChild(head);

      const title = document.createElement('h2');
      title.className = 'spark-title';
      title.textContent = spark.title || '';
      card.appendChild(title);

      if (spark.oneLiner) {
        const oneLiner = document.createElement('p');
        oneLiner.className = 'spark-oneliner';
        oneLiner.textContent = spark.oneLiner;
        card.appendChild(oneLiner);
      }

      if (spark.insight) {
        const insight = document.createElement('p');
        insight.className = 'spark-insight';
        insight.textContent = spark.insight;
        card.appendChild(insight);
      }

      if (spark.experiment) {
        const expBox = document.createElement('div');
        expBox.className = 'spark-experiment';

        const expLabel = document.createElement('div');
        expLabel.className = 'spark-experiment-label';
        expLabel.textContent = '⏱ 15 分钟微实验';

        const expText = document.createElement('div');
        expText.className = 'spark-experiment-text';
        expText.textContent = spark.experiment;

        expBox.appendChild(expLabel);
        expBox.appendChild(expText);
        card.appendChild(expBox);
      }

      const sources = Array.isArray(spark.sources) ? spark.sources : [];
      if (sources.length) {
        const sourcesWrap = document.createElement('div');
        sourcesWrap.className = 'spark-sources';
        sources.forEach((src) => {
          const safeUrl = isSafeHttpUrl(src.url) ? src.url.trim() : '';
          const el = document.createElement(safeUrl ? 'a' : 'span');
          el.className = 'spark-source-link';
          if (safeUrl) {
            el.href = safeUrl;
            el.target = '_blank';
            el.rel = 'noopener noreferrer';
          }

          if (src.channel) {
            const ch = document.createElement('span');
            ch.className = 'spark-source-ch';
            ch.textContent = String(src.channel).toUpperCase();
            el.appendChild(ch);
          }

          const titleSpan = document.createElement('span');
          titleSpan.className = 'spark-source-title';
          titleSpan.textContent = src.title || '查看来源';
          el.appendChild(titleSpan);

          sourcesWrap.appendChild(el);
        });
        card.appendChild(sourcesWrap);
      }

      const actions = document.createElement('div');
      actions.className = 'spark-actions';

      const sparkKey = getSparkKey(date, spark);
      const bookmarkedNow = isBookmarked(sparkKey);
      const starBtn = document.createElement('button');
      starBtn.type = 'button';
      starBtn.className = 'spark-action-btn' + (bookmarkedNow ? ' bookmarked' : '');
      starBtn.textContent = bookmarkedNow ? '★ 已收藏' : '☆ 收藏';
      starBtn.addEventListener('click', () => {
        const active = toggleBookmark(date, weekday, spark);
        starBtn.classList.toggle('bookmarked', active);
        starBtn.textContent = active ? '★ 已收藏' : '☆ 收藏';
        renderInspirationView();
      });
      actions.appendChild(starBtn);

      const promptLabel = '📋 复制 Prompt';
      const promptBtn = document.createElement('button');
      promptBtn.type = 'button';
      promptBtn.className = 'spark-action-btn';
      promptBtn.textContent = promptLabel;
      promptBtn.addEventListener('click', () => {
        copyTextWithFeedback(buildSparkPrompt(spark, date), promptBtn, promptLabel);
      });
      actions.appendChild(promptBtn);

      const mdLabel = '📝 复制 MD';
      const mdBtn = document.createElement('button');
      mdBtn.type = 'button';
      mdBtn.className = 'spark-action-btn';
      mdBtn.textContent = mdLabel;
      mdBtn.addEventListener('click', () => {
        copyTextWithFeedback(buildSparkMarkdown(spark, date), mdBtn, mdLabel);
      });
      actions.appendChild(mdBtn);

      card.appendChild(actions);
      return card;
    }

    function formatShortDate(dateStr, weekday, isFirst) {
      const parts = String(dateStr || '').split('-');
      const short = parts.length === 3 ? `${parts[1]}-${parts[2]}` : dateStr;
      const suffix = weekday ? ` ${weekday}` : '';
      return isFirst ? `${short}${suffix} · 最新` : `${short}${suffix}`;
    }

    function buildWeeklyBriefCard(brief) {
      const card = document.createElement('section');
      card.className = 'weekly-brief-card wake';
      card.setAttribute('aria-label', '本周灵感复盘');

      const head = document.createElement('div');
      head.className = 'weekly-brief-head';

      const meta = document.createElement('div');
      meta.className = 'weekly-brief-meta';

      const badge = document.createElement('span');
      badge.className = 'weekly-brief-badge';
      const period = brief.periodStart && brief.periodEnd ? ` · ${brief.periodStart} ~ ${brief.periodEnd}` : '';
      badge.textContent = `🗓️ 本周灵感复盘${period}`;
      meta.appendChild(badge);

      const headline = document.createElement('div');
      headline.className = 'weekly-brief-headline';
      headline.textContent = brief.headline || '本周跨界信号复盘';
      meta.appendChild(headline);

      head.appendChild(meta);

      const toggleBtn = document.createElement('button');
      toggleBtn.type = 'button';
      toggleBtn.className = 'weekly-brief-toggle';
      toggleBtn.textContent = weeklyBriefExpanded ? '收起复盘 ▲' : '展开复盘 ▼';
      toggleBtn.addEventListener('click', () => {
        weeklyBriefExpanded = !weeklyBriefExpanded;
        renderInspirationView();
      });
      head.appendChild(toggleBtn);
      card.appendChild(head);

      if (!weeklyBriefExpanded) {
        return card;
      }

      const body = document.createElement('div');
      body.className = 'weekly-brief-body';

      const themes = Array.isArray(brief.themes) ? brief.themes : [];
      if (themes.length) {
        const themesGrid = document.createElement('div');
        themesGrid.className = 'weekly-themes-grid';
        themes.forEach((theme, idx) => {
          const item = document.createElement('article');
          item.className = 'weekly-theme-item';

          const tTitle = document.createElement('h3');
          tTitle.className = 'weekly-theme-title';
          tTitle.textContent = `${idx + 1}. ${theme.title || ''}`;
          item.appendChild(tTitle);

          if (theme.signal) {
            const tSignal = document.createElement('p');
            tSignal.className = 'weekly-theme-signal';
            tSignal.textContent = theme.signal;
            item.appendChild(tSignal);
          }

          if (theme.implication) {
            const tImp = document.createElement('p');
            tImp.className = 'weekly-theme-imp';
            tImp.textContent = `→ ${theme.implication}`;
            item.appendChild(tImp);
          }

          const relDates = Array.isArray(theme.relatedDates) ? theme.relatedDates : [];
          if (relDates.length) {
            const datesWrap = document.createElement('div');
            datesWrap.className = 'weekly-theme-dates';
            relDates.forEach((d) => {
              const chip = document.createElement('span');
              chip.className = 'weekly-date-chip';
              chip.textContent = d;
              datesWrap.appendChild(chip);
            });
            item.appendChild(datesWrap);
          }

          themesGrid.appendChild(item);
        });
        body.appendChild(themesGrid);
      }

      const project = brief.weekendProject;
      if (project && project.title) {
        const projBox = document.createElement('div');
        projBox.className = 'weekly-project-box';

        const projTop = document.createElement('div');
        projTop.className = 'weekly-project-top';

        const projLabel = document.createElement('span');
        projLabel.className = 'weekly-project-label';
        projLabel.textContent = '🛠️ 周末 2 小时微实验';
        projTop.appendChild(projLabel);

        if (project.starterPrompt) {
          const copyLabel = '📋 复制启动 Prompt';
          const copyBtn = document.createElement('button');
          copyBtn.type = 'button';
          copyBtn.className = 'weekly-copy-btn';
          copyBtn.textContent = copyLabel;
          copyBtn.addEventListener('click', () => {
            copyTextWithFeedback(project.starterPrompt, copyBtn, copyLabel);
          });
          projTop.appendChild(copyBtn);
        }
        projBox.appendChild(projTop);

        const projTitle = document.createElement('div');
        projTitle.className = 'weekly-project-title';
        projTitle.textContent = project.title;
        projBox.appendChild(projTitle);

        if (project.goal) {
          const projGoal = document.createElement('p');
          projGoal.className = 'weekly-project-goal';
          projGoal.textContent = project.goal;
          projBox.appendChild(projGoal);
        }

        const steps = Array.isArray(project.steps) ? project.steps : [];
        if (steps.length) {
          const ol = document.createElement('ol');
          ol.className = 'weekly-project-steps';
          steps.forEach((step) => {
            const li = document.createElement('li');
            li.textContent = step;
            ol.appendChild(li);
          });
          projBox.appendChild(ol);
        }

        body.appendChild(projBox);
      }

      card.appendChild(body);
      return card;
    }

    function renderInspirationView() {
      const view = document.getElementById('inspirationView');
      view.innerHTML = '';

      if (weeklyBriefData && Array.isArray(weeklyBriefData.themes) && weeklyBriefData.themes.length) {
        view.appendChild(buildWeeklyBriefCard(weeklyBriefData));
      }

      const bookmarks = loadBookmarks();
      const toolbar = document.createElement('div');
      toolbar.className = 'inspiration-toolbar';

      const pills = document.createElement('div');
      pills.className = 'history-pills';

      inspirationEntries.forEach((entry, idx) => {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'history-pill' + (selectedInspirationTab === entry.date ? ' active' : '');
        btn.textContent = formatShortDate(entry.date, entry.weekday, idx === 0);
        btn.addEventListener('click', () => {
          selectedInspirationTab = entry.date;
          renderInspirationView();
        });
        pills.appendChild(btn);
      });

      const bmBtn = document.createElement('button');
      bmBtn.type = 'button';
      bmBtn.className = 'history-pill bookmark-pill' + (selectedInspirationTab === BOOKMARKS_TAB_ID ? ' active' : '');
      bmBtn.textContent = `★ 已收藏 (${bookmarks.length})`;
      bmBtn.addEventListener('click', () => {
        selectedInspirationTab = BOOKMARKS_TAB_ID;
        renderInspirationView();
      });
      pills.appendChild(bmBtn);

      toolbar.appendChild(pills);

      if (selectedInspirationTab === BOOKMARKS_TAB_ID && bookmarks.length) {
        const exportBar = document.createElement('div');
        exportBar.className = 'bookmark-export-bar';

        const copyAllLabel = '📋 复制全部 MD';
        const copyAllBtn = document.createElement('button');
        copyAllBtn.type = 'button';
        copyAllBtn.className = 'spark-action-btn';
        copyAllBtn.textContent = copyAllLabel;
        copyAllBtn.addEventListener('click', () => {
          copyTextWithFeedback(buildAllBookmarksMarkdown(bookmarks), copyAllBtn, copyAllLabel);
        });
        exportBar.appendChild(copyAllBtn);

        const dlBtn = document.createElement('button');
        dlBtn.type = 'button';
        dlBtn.className = 'spark-action-btn';
        dlBtn.textContent = '📥 导出 .md';
        dlBtn.addEventListener('click', () => downloadBookmarksMarkdown(bookmarks));
        exportBar.appendChild(dlBtn);

        toolbar.appendChild(exportBar);
      }

      view.appendChild(toolbar);

      const kw = searchKeyword.trim().toLowerCase();
      const matchesSpark = (spark) => {
        if (!kw) return true;
        const hay = [spark.title, spark.oneLiner, spark.insight, spark.experiment, spark.lensLabel]
          .filter(Boolean)
          .join(' ')
          .toLowerCase();
        return hay.includes(kw);
      };

      if (selectedInspirationTab === BOOKMARKS_TAB_ID) {
        const filteredBm = bookmarks.filter((item) => matchesSpark(item.spark || {}));
        document.getElementById('updatedAt').textContent = `本地收藏 · ${filteredBm.length} 条`;
        const grid = document.createElement('div');
        grid.className = 'inspiration-grid';
        if (!filteredBm.length) {
          const empty = document.createElement('div');
          empty.className = 'empty-state';
          empty.textContent = bookmarks.length
            ? '没有匹配的收藏灵感，试试换个搜索词。'
            : '还没有收藏任何灵感卡。点击任意卡片底部的「☆ 收藏」，就能跨天保存在本地浏览器。';
          grid.appendChild(empty);
        } else {
          filteredBm.forEach((item, idx) => {
            grid.appendChild(buildSparkCard(item.spark, item.date, item.weekday, idx, true));
          });
        }
        view.appendChild(grid);
        return;
      }

      const activeEntry = inspirationEntries.find((e) => e.date === selectedInspirationTab) || inspirationEntries[0];
      if (!activeEntry) {
        const empty = document.createElement('div');
        empty.className = 'empty-state';
        empty.textContent = '今日暂未生成灵感卡片，请先运行一次每日任务。';
        view.appendChild(empty);
        return;
      }

      document.getElementById('updatedAt').textContent = `${activeEntry.date || ''} ${activeEntry.weekday || ''}`.trim() || '今日';

      if (activeEntry.intro) {
        const introBox = document.createElement('div');
        introBox.className = 'inspiration-intro wake';

        const introTag = document.createElement('div');
        introTag.className = 'inspiration-intro-tag';
        introTag.textContent = `✦ INSPIRATION BRIEF · ${activeEntry.date || ''}`;

        const introText = document.createElement('div');
        introText.className = 'inspiration-intro-text';
        introText.textContent = activeEntry.intro;

        introBox.appendChild(introTag);
        introBox.appendChild(introText);
        view.appendChild(introBox);
      }

      const sparks = (Array.isArray(activeEntry.sparks) ? activeEntry.sparks : []).filter(matchesSpark);
      const grid = document.createElement('div');
      grid.className = 'inspiration-grid';

      if (!sparks.length) {
        const empty = document.createElement('div');
        empty.className = 'empty-state';
        empty.textContent = kw ? '当前日期下没有匹配该关键词的灵感卡。' : '该日期暂未记录灵感卡片。';
        grid.appendChild(empty);
      } else {
        sparks.forEach((spark, idx) => {
          grid.appendChild(buildSparkCard(spark, activeEntry.date, activeEntry.weekday, idx, false));
        });
      }

      view.appendChild(grid);
    }

    function renderErrorEmptyState(container, prefixText, codeText, suffixText) {
      if (!container) return;
      container.innerHTML = '';
      const empty = document.createElement('div');
      empty.className = 'empty-state';
      empty.appendChild(document.createTextNode(prefixText));
      if (codeText) {
        const code = document.createElement('code');
        code.textContent = codeText;
        empty.appendChild(code);
      }
      if (suffixText) {
        empty.appendChild(document.createTextNode(suffixText));
      }
      container.appendChild(empty);
    }

    function resetChannelMetrics(headlineMsg) {
      animateNumber(document.getElementById('kpiTotal'), 0, 200);
      animateNumber(document.getElementById('kpiSources'), 0, 200);
      animateNumber(document.getElementById('donutNum'), 0, 200);
      document.getElementById('kpiTopCat').textContent = '-';
      document.getElementById('kpiTopCatMeta').textContent = '暂无数据';
      document.getElementById('updatedAt').textContent = '加载失败';
      document.getElementById('headlineText').textContent = headlineMsg;
      document.getElementById('compactHeadline').textContent = headlineMsg;
      document.getElementById('compactTotal').textContent = '0 条精选';
      document.getElementById('compactSources').textContent = '0 个信源';
      document.getElementById('listTitle').textContent = '全部精选资讯';
      document.getElementById('resultCount').textContent = '0 条';
    }

    async function loadInspirations() {
      const seq = ++channelLoadSeq;
      setInspirationMode(true);
      document.getElementById('heroTitle').textContent = '✦ 今日灵感';
      document.getElementById('heroSub').textContent = '不限类目的 4 种思维透镜 · 支持 14 天历史回看、本地收藏与一键带走 Prompt / Markdown';
      document.getElementById('updatedAt').textContent = '加载中…';

      try {
        let entries = [];
        const histRes = await fetch('./data/inspirations_history.json?t=' + Date.now());
        if (seq !== channelLoadSeq) return;
        if (histRes.ok) {
          const histData = await histRes.json();
          if (seq !== channelLoadSeq) return;
          if (Array.isArray(histData.entries) && histData.entries.length) {
            entries = histData.entries;
          }
        }
        if (!entries.length) {
          const latestRes = await fetch('./data/inspirations.json?t=' + Date.now());
          if (seq !== channelLoadSeq) return;
          if (!latestRes.ok) throw new Error(`HTTP ${latestRes.status}`);
          const latestData = await latestRes.json();
          if (seq !== channelLoadSeq) return;
          entries = [latestData];
        }
        weeklyBriefData = null;
        try {
          const weeklyRes = await fetch('./data/weekly_brief.json?t=' + Date.now());
          if (seq !== channelLoadSeq) return;
          if (weeklyRes.ok) {
            const parsedWeekly = await weeklyRes.json();
            if (seq !== channelLoadSeq) return;
            if (parsedWeekly && Array.isArray(parsedWeekly.themes) && parsedWeekly.themes.length) {
              weeklyBriefData = parsedWeekly;
              const isMobile = window.matchMedia && window.matchMedia('(max-width: 720px)').matches;
              weeklyBriefExpanded = Boolean(!isMobile && entries[0]?.date && parsedWeekly.date === entries[0].date);
            }
          }
        } catch (_) {}

        if (seq !== channelLoadSeq) return;
        inspirationEntries = entries;
        if (selectedInspirationTab !== BOOKMARKS_TAB_ID) {
          selectedInspirationTab = entries[0]?.date || '';
        }
        renderInspirationView();
      } catch (err) {
        if (seq !== channelLoadSeq) return;
        document.getElementById('updatedAt').textContent = '加载失败';
        const view = document.getElementById('inspirationView');
        renderErrorEmptyState(view, `暂未读取到今日灵感数据（${err.message}）。请运行一次每日任务生成灵感。`, '', '');
      }
    }

    function activateSwitch(channelId) {
      if (channelId === currentChannel) return;
      currentChannel = channelId;
      activeCategory = '全部';
      const container = document.getElementById('channelSwitch');
      if (container) {
        container.querySelectorAll('.channel-btn').forEach((b) => {
          b.classList.toggle('active', b.dataset.channel === channelId);
        });
      }
      const url = new URL(window.location.href);
      url.searchParams.set('channel', channelId);
      window.history.replaceState({}, '', url);

      if (channelId === INSPIRATION_CHANNEL_ID) {
        loadInspirations();
      } else {
        loadChannel(channelId);
      }
    }

    function renderChannelSwitch() {
      const container = document.getElementById('channelSwitch');
      if (!container) return;
      container.innerHTML = '';

      channelsList.forEach((ch) => {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'channel-btn' + (ch.id === currentChannel ? ' active' : '');
        btn.dataset.channel = ch.id;
        btn.textContent = ch.displayName;
        btn.addEventListener('click', () => activateSwitch(ch.id));
        container.appendChild(btn);
      });

      const inspBtn = document.createElement('button');
      inspBtn.type = 'button';
      inspBtn.className = 'channel-btn inspiration-tab' + (currentChannel === INSPIRATION_CHANNEL_ID ? ' active' : '');
      inspBtn.dataset.channel = INSPIRATION_CHANNEL_ID;
      inspBtn.textContent = '✦ 今日灵感';
      inspBtn.addEventListener('click', () => activateSwitch(INSPIRATION_CHANNEL_ID));
      container.appendChild(inspBtn);
    }

    function syncActiveNavIndicator() {
      const activeBtn = document.querySelector('.nav-tab.active');
      moveNavIndicator(activeBtn);
    }

    window.addEventListener('resize', syncActiveNavIndicator);
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(syncActiveNavIndicator).catch(() => {});
    }
    if (typeof ResizeObserver !== 'undefined') {
      const navEl = document.getElementById('navTabs');
      if (navEl) {
        new ResizeObserver(syncActiveNavIndicator).observe(navEl);
      }
    }

    async function loadChannel(channelKey) {
      const seq = ++channelLoadSeq;
      setInspirationMode(false);
      const meta = channelsMap[channelKey] || channelsList[0];
      if (!meta) return;
      document.getElementById('heroTitle').textContent = meta.title;
      document.getElementById('heroSub').textContent = meta.sub;
      document.getElementById('headlineLabel').textContent = meta.headlineLabel;
      document.getElementById('kpiSourcesMeta').textContent = meta.sourcesMeta;
      document.getElementById('donutSub').textContent = meta.donutSub;
      document.getElementById('updatedAt').textContent = '加载中…';

      try {
        const res = await fetch(meta.dataUrl + '?t=' + Date.now());
        if (seq !== channelLoadSeq) return;
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        if (seq !== channelLoadSeq) return;

        categoriesData = Array.isArray(data.categories) ? data.categories : [];
        allItems = [];
        categoriesData.forEach((cat) => {
          (cat.items || []).forEach((item) => {
            allItems.push({
              ...item,
              category: cat.name,
              categoryColor: cat.color || '#22C55E',
            });
          });
        });

        const totalCount = allItems.length;
        const sourceCount = new Set(allItems.map((i) => i.source)).size;
        const sortedCats = [...categoriesData].sort((a, b) => (b.items || []).length - (a.items || []).length);
        const topCat = sortedCats[0];
        const topCount = topCat ? (topCat.items || []).length : 0;
        const topPct = totalCount ? Math.round((topCount / totalCount) * 100) : 0;

        document.getElementById('updatedAt').textContent = `${data.date || ''} ${data.weekday || ''}`.trim() || '今日';
        document.getElementById('headlineText').textContent = data.headline || '本期暂无趋势摘要';
        document.getElementById('compactHeadline').textContent = data.headline || meta.title;
        document.getElementById('compactTotal').textContent = `${totalCount} 条精选`;
        document.getElementById('compactSources').textContent = `${sourceCount} 个信源`;

        animateNumber(document.getElementById('kpiTotal'), totalCount);
        animateNumber(document.getElementById('kpiSources'), sourceCount);
        animateNumber(document.getElementById('donutNum'), totalCount);
        document.getElementById('kpiTopCat').textContent = topCat ? topCat.name : '-';
        document.getElementById('kpiTopCatMeta').textContent = topCat ? `占本期精选 ${topPct}%` : '暂无数据';

        renderNavTabs();
        renderCharts();
        renderNewsList();
      } catch (err) {
        if (seq !== channelLoadSeq) return;
        allItems = [];
        categoriesData = [];
        renderNavTabs();
        renderCharts();
        resetChannelMetrics('尚未生成该频道数据，请先运行一次 GitHub Actions。');
        renderErrorEmptyState(
          document.getElementById('newsGrid'),
          '无法读取 ',
          meta.dataUrl,
          `（${err.message}）。请前往 Actions → Daily AI Digest & Deploy → Run workflow 手动触发一次即可生成。`
        );
      }
    }

    async function initDashboard() {
      bindTiltCards();
      initSortable();
      loadFocusProfile();
      loadFeedHealth();
      try {
        const res = await fetch('./data/channels.json?t=' + Date.now());
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const manifest = await res.json();
        channelsList = Array.isArray(manifest.channels) ? manifest.channels : [];
        if (!channelsList.length) throw new Error('channels.json 中未定义任何频道');

        channelsMap = {};
        channelsList.forEach((ch) => {
          channelsMap[ch.id] = ch;
        });

        const requested = new URLSearchParams(window.location.search).get('channel');
        if (requested === INSPIRATION_CHANNEL_ID) {
          currentChannel = INSPIRATION_CHANNEL_ID;
        } else if (requested && channelsMap[requested]) {
          currentChannel = requested;
        } else {
          currentChannel = channelsMap[manifest.defaultChannel] ? manifest.defaultChannel : channelsList[0].id;
        }

        renderChannelSwitch();
        if (currentChannel === INSPIRATION_CHANNEL_ID) {
          await loadInspirations();
        } else {
          await loadChannel(currentChannel);
        }
      } catch (err) {
        resetChannelMetrics('频道清单加载失败，请确认 ./data/channels.json 已生成。');
        renderErrorEmptyState(
          document.getElementById('newsGrid'),
          '无法读取 ',
          './data/channels.json',
          `（${err.message}）。请通过 HTTP 服务或 GitHub Pages 打开，或运行一次 GitHub Actions 生成频道清单。`
        );
      }
    }
