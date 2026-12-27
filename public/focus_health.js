function getBeijingDateString() {
      try {
        return new Intl.DateTimeFormat('en-CA', {
          timeZone: 'Asia/Shanghai',
          year: 'numeric',
          month: '2-digit',
          day: '2-digit',
        }).format(new Date());
      } catch (_) {
        const d = new Date();
        const pad = (n) => String(n).padStart(2, '0');
        return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
      }
    }

    function formatHealthCheckedAt(raw) {
      const str = String(raw || '').trim();
      const m = str.match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/);
      return m ? `${m[1]} ${m[2]}` : str;
    }

    function buildAllBookmarksMarkdown(bookmarks) {
      const today = getBeijingDateString();
      const header = `# AI Daily 灵感收藏集\n\n> 导出日期：${today} · 共 ${bookmarks.length} 条\n`;
      const body = bookmarks
        .map((item) => buildSparkMarkdown(item.spark || {}, item.date || ''))
        .join('\n\n---\n\n');
      return `${header}\n${body}\n`;
    }

    function downloadBookmarksMarkdown(bookmarks) {
      const md = buildAllBookmarksMarkdown(bookmarks);
      const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `ai-daily-bookmarks-${getBeijingDateString()}.md`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    }

    function parseLines(raw) {
      const seen = new Set();
      const out = [];
      String(raw || '').split(/\r?\n/).forEach((line) => {
        const text = line.trim().slice(0, 120);
        if (text && !seen.has(text) && out.length < 8) {
          seen.add(text);
          out.push(text);
        }
      });
      return out;
    }

    function updateFocusButtonBadge() {
      const btn = document.getElementById('focusConfigBtn');
      const label = document.getElementById('focusConfigLabel');
      if (!btn || !label) return;
      const total = (focusProfileData.projects || []).length + (focusProfileData.blockers || []).length;
      btn.classList.toggle('has-focus', total > 0);
      label.textContent = total > 0 ? `聚焦 · ${total}` : '聚焦设置';
    }

    async function loadFocusProfile() {
      try {
        const res = await fetch('./data/focus.json?t=' + Date.now());
        if (!res.ok) return;
        const parsed = await res.json();
        if (parsed && typeof parsed === 'object') {
          focusProfileData = {
            projects: Array.isArray(parsed.projects) ? parsed.projects : [],
            blockers: Array.isArray(parsed.blockers) ? parsed.blockers : [],
            updatedAt: typeof parsed.updatedAt === 'string' ? parsed.updatedAt : '',
          };
          updateFocusButtonBadge();
        }
      } catch (_) {}
    }

    const focusModal = document.getElementById('focusModal');
    function showFocusStatus(type, msg) {
      const el = document.getElementById('focusSaveStatus');
      if (!el) return;
      el.className = `save-status show ${type}`;
      el.textContent = msg;
    }

    function openFocusModal() {
      document.getElementById('focusProjectsInput').value = (focusProfileData.projects || []).join('\n');
      document.getElementById('focusBlockersInput').value = (focusProfileData.blockers || []).join('\n');
      try {
        document.getElementById('githubPatInput').value = localStorage.getItem(GITHUB_PAT_STORAGE_KEY) || '';
      } catch (_) {}
      const statusEl = document.getElementById('focusSaveStatus');
      if (statusEl) statusEl.className = 'save-status';
      focusModal.classList.add('open');
      focusModal.setAttribute('aria-hidden', 'false');
      syncBodyModalLock();
    }

    function closeFocusModal() {
      if (!focusModal) return;
      focusModal.classList.remove('open');
      focusModal.setAttribute('aria-hidden', 'true');
      syncBodyModalLock();
    }

    function buildFocusPayloadFromForm() {
      return {
        projects: parseLines(document.getElementById('focusProjectsInput').value),
        blockers: parseLines(document.getElementById('focusBlockersInput').value),
        updatedAt: getBeijingDateString(),
      };
    }

    function encodeUtf8Base64(str) {
      const bytes = new TextEncoder().encode(str);
      let binary = '';
      bytes.forEach((b) => { binary += String.fromCharCode(b); });
      return btoa(binary);
    }

    async function saveFocusProfileToRepo() {
      const payload = buildFocusPayloadFromForm();
      const jsonText = JSON.stringify(payload, null, 2) + '\n';
      const token = document.getElementById('githubPatInput').value.trim();
      const saveBtn = document.getElementById('focusSaveBtn');

      try {
        if (token) {
          localStorage.setItem(GITHUB_PAT_STORAGE_KEY, token);
        } else {
          localStorage.removeItem(GITHUB_PAT_STORAGE_KEY);
        }
      } catch (_) {}

      if (!token) {
        try {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            await navigator.clipboard.writeText(jsonText);
          }
        } catch (_) {}
        const editUrl = `https://github.com/${FOCUS_REPO_OWNER}/${FOCUS_REPO_NAME}/edit/main/${FOCUS_FILE_PATH}`;
        window.open(editUrl, '_blank', 'noopener,noreferrer');
        focusProfileData = payload;
        updateFocusButtonBadge();
        showFocusStatus('info', '📋 已复制最新 JSON 并打开 GitHub 编辑页，粘贴替换后点 Commit changes 即可在次日早报生效。');
        return;
      }

      saveBtn.disabled = true;
      saveBtn.textContent = '正在提交…';
      try {
        const apiUrl = `https://api.github.com/repos/${FOCUS_REPO_OWNER}/${FOCUS_REPO_NAME}/contents/${FOCUS_FILE_PATH}`;
        const headers = {
          'Accept': 'application/vnd.github+json',
          'Authorization': `Bearer ${token}`,
        };
        let sha = undefined;
        const getRes = await fetch(apiUrl, { headers });
        if (getRes.ok) {
          const existing = await getRes.json();
          sha = existing.sha;
        } else if (getRes.status !== 404) {
          const errBody = await getRes.json().catch(() => ({}));
          throw new Error(errBody.message || `读取文件失败 (HTTP ${getRes.status})`);
        }

        const putBody = {
          message: 'chore: update focus profile from dashboard',
          content: encodeUtf8Base64(jsonText),
          branch: 'main',
        };
        if (sha) putBody.sha = sha;

        const putRes = await fetch(apiUrl, {
          method: 'PUT',
          headers: { ...headers, 'Content-Type': 'application/json' },
          body: JSON.stringify(putBody),
        });
        if (!putRes.ok) {
          const errBody = await putRes.json().catch(() => ({}));
          throw new Error(errBody.message || `提交失败 (HTTP ${putRes.status})`);
        }

        focusProfileData = payload;
        updateFocusButtonBadge();
        showFocusStatus('ok', '✅ 已直接提交到仓库 public/data/focus.json！下次运行每日任务时将自动按此方向生成灵感。');
      } catch (err) {
        showFocusStatus('err', `❌ 提交失败：${err.message}（请检查 Token 是否勾选了本仓库 Contents 读写权限）`);
      } finally {
        saveBtn.disabled = false;
        saveBtn.textContent = '保存到仓库';
      }
    }

    document.getElementById('focusConfigBtn').addEventListener('click', openFocusModal);
    document.getElementById('focusModalClose').addEventListener('click', closeFocusModal);
    focusModal.addEventListener('click', (e) => { if (e.target === focusModal) closeFocusModal(); });
    document.getElementById('focusSaveBtn').addEventListener('click', saveFocusProfileToRepo);
    document.getElementById('focusCopyBtn').addEventListener('click', () => {
      const jsonText = JSON.stringify(buildFocusPayloadFromForm(), null, 2) + '\n';
      copyTextWithFeedback(jsonText, document.getElementById('focusCopyBtn'), '📋 仅复制 JSON');
    });

    const healthModal = document.getElementById('healthModal');
    function closeHealthModal() {
      if (!healthModal) return;
      healthModal.classList.remove('open');
      healthModal.setAttribute('aria-hidden', 'true');
      syncBodyModalLock();
    }

    function openHealthModal() {
      if (!feedHealthData) return;
      const summary = feedHealthData.summary || {};
      const dot = document.getElementById('healthModalDot');
      dot.style.backgroundColor = summary.error > 0 ? '#EF4444' : (summary.empty > 0 ? '#F59E0B' : '#22C55E');
      document.getElementById('healthCheckedAt').textContent = formatHealthCheckedAt(feedHealthData.checkedAt);

      const summaryEl = document.getElementById('healthSummary');
      summaryEl.innerHTML = '';
      const chips = [
        `总信源 ${summary.total || 0}`,
        `正常 ${summary.ok || 0}`,
        `空源 ${summary.empty || 0}`,
        `异常 ${summary.error || 0}`,
      ];
      const chMap = feedHealthData.channels || {};
      Object.entries(chMap).forEach(([cid, st]) => {
        const stLabel = st === 'updated' ? '已更新' : (st === 'unchanged' ? '无新文跳过' : '异常');
        chips.push(`${cid.toUpperCase()}: ${stLabel}`);
      });
      chips.forEach((text) => {
        const span = document.createElement('span');
        span.className = 'health-chip';
        span.textContent = text;
        summaryEl.appendChild(span);
      });

      const listEl = document.getElementById('healthList');
      listEl.innerHTML = '';
      (Array.isArray(feedHealthData.feeds) ? feedHealthData.feeds : []).forEach((f) => {
        const row = document.createElement('div');
        row.className = 'health-row';

        const left = document.createElement('div');
        left.className = 'health-row-left';

        const name = document.createElement('div');
        name.className = 'health-row-name';
        name.textContent = `[${String(f.channelId || '').toUpperCase()}] ${f.feedName || ''}`;
        left.appendChild(name);

        if (f.error) {
          const err = document.createElement('div');
          err.className = 'health-row-err';
          err.textContent = f.error;
          left.appendChild(err);
        }
        row.appendChild(left);

        const badge = document.createElement('span');
        badge.className = `health-badge ${f.status || 'ok'}`;
        const stText = f.status === 'ok' ? `${f.articleCount || 0} 条 · ${f.durationMs || 0}ms` : (f.status === 'empty' ? '0 条' : '抓取失败');
        badge.textContent = stText;
        row.appendChild(badge);

        listEl.appendChild(row);
      });

      healthModal.classList.add('open');
      healthModal.setAttribute('aria-hidden', 'false');
      syncBodyModalLock();
    }

    async function loadFeedHealth() {
      try {
        const res = await fetch('./data/feed_health.json?t=' + Date.now());
        if (!res.ok) return;
        const data = await res.json();
        if (!data || !data.summary) return;
        feedHealthData = data;
        const pill = document.getElementById('healthPill');
        const dot = document.getElementById('healthDot');
        const text = document.getElementById('healthText');
        const { ok = 0, total = 0, error = 0, empty = 0 } = data.summary;
        dot.className = 'health-dot' + (error > 0 ? ' err' : (empty > 0 ? ' warn' : ''));
        text.textContent = `信源 ${ok}/${total}`;
        pill.hidden = false;
      } catch (_) {}
    }

    document.getElementById('healthPill').addEventListener('click', openHealthModal);
    document.getElementById('healthModalClose').addEventListener('click', closeHealthModal);
    healthModal.addEventListener('click', (e) => { if (e.target === healthModal) closeHealthModal(); });

initDashboard();
