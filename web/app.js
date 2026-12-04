/**
 * ИИ-наставник УрФУ — frontend
 * Работает с FastAPI-бэкендом из mentor/api.py
 */
(() => {
  'use strict';

  // -------------------- State --------------------
  const state = {
    route: 'dashboard',
    studyTab: 'plan',
    profileTab: 'tasks',
    userId: Number(localStorage.getItem('mentor_user_id') || 0) || null,
    user: null,
    stats: null,
    disciplines: [],
    documents: [],
    goals: [],
    tasks: [],
    schedule: [],
    progress: null,
    taskFilter: 'all',
    planDays: 14,
    chatBusy: false,
    confirm: null,
  };

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const WEEKDAYS = ['Понедельник', 'Вторник', 'Среда', 'Четверг', 'Пятница', 'Суббота', 'Воскресенье'];

  class OfflineError extends Error {
    constructor() {
      super('Нет связи с сервером');
      this.name = 'OfflineError';
    }
  }

  // -------------------- Utils --------------------
  function escapeHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function fmtDate(iso) {
    if (!iso) return '';
    const d = new Date(iso + 'T00:00:00');
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' });
  }

  function fmtDateShort(iso) {
    if (!iso) return '';
    const d = new Date(iso + 'T00:00:00');
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleDateString('ru-RU', { day: 'numeric', month: 'short' });
  }

  function dayName(n) {
    return WEEKDAYS[Number(n)] || 'День';
  }

  function initials(name) {
    const parts = String(name || '').trim().split(/\s+/).filter(Boolean);
    if (!parts.length) return '?';
    return parts.slice(0, 2).map((p) => p[0].toUpperCase()).join('');
  }

  // -------------------- Offline handling --------------------
  let isOffline = false;

  function setOffline(flag) {
    isOffline = flag;
    const banner = $('#offlineBanner');
    if (banner) banner.classList.toggle('is-hidden', !flag);
    if (flag) setStatus(false);
  }

  function toast(message, type = 'info', timeout = 3200) {
    if (isOffline && type === 'error') return;
    const box = $('#toasts');
    if (!box) return;
    const el = document.createElement('div');
    el.className = `toast toast--${type}`;
    el.textContent = message;
    box.appendChild(el);
    setTimeout(() => {
      el.classList.add('is-leaving');
      setTimeout(() => el.remove(), 200);
    }, timeout);
  }

  async function api(path, options = {}) {
    const opts = { headers: { ...(options.headers || {}) }, ...options };
    if (opts.body && !(opts.body instanceof FormData) && !opts.headers['Content-Type']) {
      opts.headers['Content-Type'] = 'application/json';
      if (typeof opts.body !== 'string') opts.body = JSON.stringify(opts.body);
    }

    let res;
    try {
      res = await fetch(path, opts);
    } catch (err) {
      setOffline(true);
      throw new OfflineError();
    }

    setOffline(false);

    const text = await res.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch { data = { raw: text }; }

    if (!res.ok) {
      const detail = data?.detail || data?.message || `Ошибка ${res.status}`;
      const error = new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
      error.status = res.status;
      error.data = data;
      throw error;
    }
    return data;
  }

  // -------------------- Markdown (safe, minimal) --------------------
  function renderMarkdown(text) {
    const src = String(text ?? '').replace(/\r\n/g, '\n');
    const lines = src.split('\n');
    let html = '';
    let inList = null;
    let para = [];

    const flushPara = () => {
      if (!para.length) return;
      html += `<p>${inlineMd(para.join(' '))}</p>`;
      para = [];
    };
    const closeList = () => {
      if (inList) { html += `</${inList}>`; inList = null; }
    };

    for (let i = 0; i < lines.length; i++) {
      const trimmed = lines[i].trim();
      if (!trimmed) { flushPara(); closeList(); continue; }

      // Markdown table
      const next = (lines[i + 1] || '').trim();
      if (trimmed.startsWith('|') && next.startsWith('|') && /^[|\s:-]+$/.test(next) && next.includes('-')) {
        flushPara(); closeList();
        const parseRow = (row) => row.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim());
        const header = parseRow(trimmed);
        const rows = [];
        let j = i + 2;
        while (j < lines.length && lines[j].trim().startsWith('|')) {
          rows.push(parseRow(lines[j]));
          j++;
        }
        html += `<div class="table-wrap"><table><thead><tr>${header.map((h) => `<th>${inlineMd(h)}</th>`).join('')}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${inlineMd(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
        i = j - 1;
        continue;
      }

      const h = trimmed.match(/^(#{1,4})\s+(.*)$/);
      if (h) {
        flushPara(); closeList();
        const level = h[1].length;
        html += `<h${level}>${inlineMd(h[2])}</h${level}>`;
        continue;
      }

      if (/^(-{3,}|\*{3,})$/.test(trimmed)) {
        flushPara(); closeList();
        html += '<hr>';
        continue;
      }

      const bq = trimmed.match(/^>\s?(.*)$/);
      if (bq) {
        flushPara(); closeList();
        html += `<blockquote>${inlineMd(bq[1])}</blockquote>`;
        continue;
      }

      const ul = trimmed.match(/^[-*•]\s+(.*)$/);
      if (ul) {
        flushPara();
        if (inList !== 'ul') { closeList(); html += '<ul>'; inList = 'ul'; }
        html += `<li>${inlineMd(ul[1])}</li>`;
        continue;
      }

      const ol = trimmed.match(/^(\d+)[.)]\s+(.*)$/);
      if (ol) {
        flushPara();
        if (inList !== 'ol') { closeList(); html += '<ol>'; inList = 'ol'; }
        html += `<li>${inlineMd(ol[2])}</li>`;
        continue;
      }

      closeList();
      para.push(trimmed);
    }
    flushPara(); closeList();
    return html || `<p>${inlineMd(src)}</p>`;
  }

  function inlineMd(text) {
    let s = escapeHtml(text);
    s = s.replace(/`([^`]+)`/g, '<code>$1</code>');
    s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/\[(\d{1,2})\]/g, '<span class="cite">[$1]</span>');
    return s;
  }

  // -------------------- Routing --------------------
  const ROUTE_META = {
    dashboard: { title: 'Обзор', eyebrow: 'Рабочее пространство' },
    chat:      { title: 'Наставник', eyebrow: 'Вопросы и ответы' },
    study:     { title: 'Учёба', eyebrow: 'План и проверка знаний' },
    knowledge: { title: 'База знаний', eyebrow: 'Документы и дисциплины' },
    profile:   { title: 'Профиль', eyebrow: 'Мой прогресс' },
  };

  function setRoute(route, opts = {}) {
    if (!ROUTE_META[route]) route = 'dashboard';
    state.route = route;

    $$('.view').forEach((v) => v.classList.toggle('is-active', v.id === `view-${route}`));
    $$('.nav__item[data-route]').forEach((btn) => btn.classList.toggle('is-active', btn.dataset.route === route));

    const meta = ROUTE_META[route];
    $('#pageTitle').textContent = meta.title;
    $('#pageEyebrow').textContent = meta.eyebrow;

    if (opts.studyTab) setStudyTab(opts.studyTab);
    if (opts.profileTab) setProfileTab(opts.profileTab);

    if (opts.push !== false) location.hash = `#/${route}`;
    closeSidebar();
    window.scrollTo({ top: 0, behavior: 'smooth' });

    if (route === 'profile') refreshPersonal();
    if (route === 'knowledge') refreshKnowledge();
  }

  function routeFromHash() {
    const m = (location.hash || '').match(/^#\/([a-z-]+)/);
    return m && ROUTE_META[m[1]] ? m[1] : 'dashboard';
  }

  function setStudyTab(tab) {
    if (!['plan', 'quiz'].includes(tab)) tab = 'plan';
    state.studyTab = tab;
    $$('#studyTabs .segmented__btn').forEach((b) => b.classList.toggle('is-active', b.dataset.studyTab === tab));
    $('#study-plan').classList.toggle('is-active', tab === 'plan');
    $('#study-quiz').classList.toggle('is-active', tab === 'quiz');
  }

  function setProfileTab(tab) {
    if (!['tasks', 'schedule', 'goals'].includes(tab)) tab = 'tasks';
    state.profileTab = tab;
    $$('#profileTabs .segmented__btn').forEach((b) => b.classList.toggle('is-active', b.dataset.profileTab === tab));
    $$('.profile-tab').forEach((p) => p.classList.toggle('is-active', p.id === `ptab-${tab}`));
  }

  function openSidebar() {
    $('#sidebar').classList.add('is-open');
    $('#sidebarOverlay').classList.add('is-open');
  }
  function closeSidebar() {
    $('#sidebar').classList.remove('is-open');
    $('#sidebarOverlay').classList.remove('is-open');
  }

  // -------------------- Data loading --------------------
  async function loadHealth() {
    try {
      const h = await api('/api/health');
      state.stats = h;
      setStatus(true, h);
      return h;
    } catch (e) {
      if (e instanceof OfflineError) setStatus(false);
      return null;
    }
  }

  function setStatus(ok, h) {
    const dot = $('#statusDot');
    const text = $('#statusText');
    if (ok) {
      dot.classList.add('is-ok');
      dot.classList.remove('is-bad');
      const docs = h?.documents ?? 0;
      text.textContent = docs ? `База готова · ${docs} док.` : 'Сервис онлайн';
    } else {
      dot.classList.add('is-bad');
      dot.classList.remove('is-ok');
      text.textContent = 'Нет связи';
    }
  }

  async function loadStats() {
    try {
      const s = await api('/api/stats');
      state.stats = s;
      renderStats();
      return s;
    } catch (e) {
      if (!(e instanceof OfflineError)) console.warn('stats error', e);
      return null;
    }
  }

  async function loadDisciplines() {
    try {
      const d = await api('/api/disciplines');
      state.disciplines = d?.items || [];
      renderDisciplines();
      fillDisciplineSelects();
      return state.disciplines;
    } catch (e) {
      if (!(e instanceof OfflineError)) console.warn('disciplines error', e);
      return [];
    }
  }

  async function loadDocuments() {
    try {
      const d = await api('/api/documents');
      state.documents = d?.items || [];
      renderDocuments();
      return state.documents;
    } catch (e) {
      if (!(e instanceof OfflineError)) console.warn('documents error', e);
      return [];
    }
  }

  async function refreshKnowledge() {
    await Promise.allSettled([loadStats(), loadDisciplines(), loadDocuments()]);
  }

  // -------------------- Render: stats / disciplines / documents --------------------
  function renderStats() {
    const s = state.stats || {};
    const docs = s.documents ?? 0;
    const chunks = s.chunks ?? 0;
    const disc = state.disciplines?.length ?? 0;

    $('#statDocs').textContent = docs;
    $('#statChunks').textContent = chunks;
    $('#statDisciplines').textContent = disc;
    $('#kbDocs').textContent = docs;
    $('#kbChunks').textContent = chunks;
    $('#kbDisciplines').textContent = disc;

    const note = $('#dashNote');
    if (note) {
      note.textContent = docs > 0
        ? 'База готова к работе'
        : 'База пуста — загрузите документы или демо-данные';
    }

    $('#metaEmbedder').textContent = s.embedder || '—';
    $('#metaStore').textContent = s.vector_backend || '—';
    $('#metaLlm').textContent = s.llm_provider || 'extractive';
    $('#footerMeta').textContent = `${s.llm_provider || 'extractive'} · ${s.embedder ? 'embeddings' : 'offline'}`;
  }

  function renderDisciplines() {
    const list = state.disciplines || [];
    const box = $('#kbDisciplineCards');
    if (!box) return;

    if (!list.length) {
      box.innerHTML = '<div class="empty-hint">Пока пусто.</div>';
    } else {
      const colors = ['', '#5FCBAF', '#F0B58F', '#A9A6E8'];
      box.innerHTML = list.map((d, i) => {
        const name = d.name || 'Без названия';
        const chunks = d.chunks ?? 0;
        return `<span class="discipline-chip" title="${escapeHtml((d.sources || []).join(', '))}">
          <span class="discipline-chip__dot" style="background:${colors[i % colors.length]}"></span>
          ${escapeHtml(name)}
          <span class="discipline-chip__count">${chunks}</span>
        </span>`;
      }).join('');
    }

    $('#kbDisciplines').textContent = list.length;
    $('#statDisciplines').textContent = list.length;
  }

  function fillDisciplineSelects() {
    const list = state.disciplines || [];
    const options = ['<option value="">Все дисциплины</option>']
      .concat(list.map((d) => `<option value="${escapeHtml(d.name)}">${escapeHtml(d.name)}</option>`))
      .join('');

    ['chatDiscipline', 'planDiscipline', 'quizDiscipline'].forEach((id) => {
      const el = document.getElementById(id);
      if (!el) return;
      const prev = el.value;
      el.innerHTML = options;
      if (prev) el.value = prev;
    });
  }

  function renderDocuments() {
    const list = state.documents || [];
    const box = $('#docList');
    if (!box) return;

    if (!list.length) {
      box.innerHTML = '<div class="empty-hint">Документы ещё не загружены. Нажмите «Демо-данные», чтобы начать.</div>';
      return;
    }

    box.innerHTML = list.map((doc) => {
      const name = doc.source || doc.filename || doc.name || 'Документ';
      const ext = (name.split('.').pop() || 'file').slice(0, 4).toUpperCase();
      const disc = doc.discipline ? escapeHtml(doc.discipline) : 'Дисциплина не определена';
      const chunks = doc.chunks ?? null;
      return `<div class="doc-item">
        <div class="doc-item__icon">${escapeHtml(ext)}</div>
        <div class="doc-item__body">
          <div class="doc-item__name">${escapeHtml(name)}</div>
          <div class="doc-item__meta">${disc}${chunks != null ? ` · ${chunks} фр.` : ''}</div>
        </div>
      </div>`;
    }).join('');
  }

  // -------------------- Chat --------------------
  function appendMessage(role, text, meta = {}) {
    const wrap = $('#chatMessages');
    const el = document.createElement('div');
    el.className = `message message--${role === 'user' ? 'user' : 'bot'}`;

    const avatar = role === 'user'
      ? `<div class="message__avatar">${escapeHtml(initials(state.user?.display_name || 'Вы'))}</div>`
      : '<div class="message__avatar">AI</div>';
    const name = role === 'user' ? (state.user?.display_name || 'Вы') : 'Наставник';

    let metaHtml = '';
    if (meta.provider || meta.elapsed_ms) {
      const badges = [];
      if (meta.refused) badges.push('<span class="badge badge--warn">Нет точного ответа</span>');
      else if (meta.confident === true) badges.push('<span class="badge badge--ok">Найдено в документах</span>');
      if (meta.provider) badges.push(`<span class="badge badge--soft">${escapeHtml(meta.provider)}</span>`);
      if (meta.elapsed_ms) badges.push(`<span class="badge">${Math.round(meta.elapsed_ms)} мс</span>`);
      if (badges.length) metaHtml = `<div class="message__meta">${badges.join('')}</div>`;
    }

    let sourcesHtml = '';
    const sources = meta.sources || [];
    if (sources.length) {
      const items = sources.map((s, i) => {
        const n = s.n || (i + 1);
        const nameSrc = s.source || s.file || s.document || 'Источник';
        const section = s.section ? ` · ${escapeHtml(s.section)}` : '';
        const page = s.page ? ` · стр. ${escapeHtml(String(s.page))}` : '';
        const quote = s.snippet || s.text || s.quote || '';
        return `<div class="source-item">
          <div class="source-item__head"><span class="source-item__n">[${n}]</span><span>${escapeHtml(nameSrc)}${section}${page}</span></div>
          ${quote ? `<div class="source-item__quote">${escapeHtml(String(quote).slice(0, 280))}${String(quote).length > 280 ? '…' : ''}</div>` : ''}
        </div>`;
      }).join('');
      sourcesHtml = `<div class="sources">
        <button type="button" class="sources__toggle" data-toggle-sources>
          <span>Источники (${sources.length})</span>
          <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8"><path d="m6 9 6 6 6-6"/></svg>
        </button>
        <div class="sources__list is-hidden">${items}</div>
      </div>`;
    }

    el.innerHTML = `
      ${avatar}
      <div class="message__bubble">
        <p class="message__name">${escapeHtml(name)}</p>
        <div class="message__text">${renderMarkdown(text)}</div>
        ${metaHtml}
        ${sourcesHtml}
      </div>`;

    wrap.appendChild(el);
    wrap.scrollTop = wrap.scrollHeight;
    return el;
  }

  function appendTyping() {
    const wrap = $('#chatMessages');
    const el = document.createElement('div');
    el.className = 'message message--bot';
    el.id = 'typingMsg';
    el.innerHTML = `
      <div class="message__avatar">AI</div>
      <div class="message__bubble">
        <p class="message__name">Наставник</p>
        <div class="typing"><span></span><span></span><span></span></div>
      </div>`;
    wrap.appendChild(el);
    wrap.scrollTop = wrap.scrollHeight;
  }

  function removeTyping() {
    $('#typingMsg')?.remove();
  }

  async function sendChat(question) {
    const q = String(question || '').trim();
    if (!q || state.chatBusy) return;

    state.chatBusy = true;
    $('#chatSendBtn').disabled = true;
    $('#chatSuggestions').style.display = 'none';

    appendMessage('user', q);
    $('#chatInput').value = '';
    autoGrow($('#chatInput'));
    appendTyping();

    try {
      const payload = { question: q };
      const disc = $('#chatDiscipline').value;
      if (disc) payload.discipline = disc;
      if (state.userId) payload.user_id = state.userId;

      const res = await api('/api/ask', { method: 'POST', body: payload });
      removeTyping();
      appendMessage('bot', res?.answer || '(пустой ответ)', {
        sources: res?.sources || [],
        provider: res?.provider,
        elapsed_ms: res?.elapsed_ms,
        confident: res?.confident,
        refused: res?.refused,
      });
    } catch (e) {
      removeTyping();
      if (e instanceof OfflineError) {
        appendMessage('bot', 'Нет связи с сервером. Запустите `py -m mentor.cli serve` и обновите страницу.');
      } else {
        appendMessage('bot', `Не удалось получить ответ: ${e.message}`, { refused: true });
        toast(e.message, 'error');
      }
    } finally {
      state.chatBusy = false;
      $('#chatSendBtn').disabled = false;
      $('#chatInput').focus();
    }
  }

  function clearChat() {
    $('#chatMessages').innerHTML = `
      <div class="message message--bot">
        <div class="message__avatar" aria-hidden="true">AI</div>
        <div class="message__bubble">
          <p class="message__name">Наставник</p>
          <div class="message__text">Привет! Я помогу разобраться в учебных планах и рабочих программах. Спросите о сроках, лабораторных, зачётах или попросите составить план подготовки.</div>
        </div>
      </div>`;
    $('#chatSuggestions').style.display = '';
  }

  function autoGrow(el) {
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 160) + 'px';
  }

  // -------------------- Plan / Quiz --------------------
  async function runPlan(e) {
    e?.preventDefault();
    const btn = $('#planSubmit');
    const out = $('#planResult');
    btn.disabled = true;
    out.innerHTML = '<div class="empty-state"><div class="typing" style="justify-content:center"><span></span><span></span><span></span></div><p class="empty-state__text" style="margin-top:10px;">Собираю план по документам…</p></div>';

    try {
      const payload = { days: state.planDays };
      const disc = $('#planDiscipline').value;
      if (disc) payload.discipline = disc;
      const res = await api('/api/plan', { method: 'POST', body: payload });
      renderAnswerResult(out, res, 'План готов');
    } catch (err) {
      out.innerHTML = `<div class="empty-state"><p class="empty-state__title">Не удалось составить план</p><p class="empty-state__text">${escapeHtml(err.message)}</p></div>`;
      if (!(err instanceof OfflineError)) toast(err.message, 'error');
    } finally {
      btn.disabled = false;
    }
  }

  async function runQuiz(e) {
    e?.preventDefault();
    const btn = $('#quizSubmit');
    const out = $('#quizResult');
    btn.disabled = true;
    out.innerHTML = '<div class="empty-state"><div class="typing" style="justify-content:center"><span></span><span></span><span></span></div><p class="empty-state__text" style="margin-top:10px;">Готовлю вопросы по теме…</p></div>';

    try {
      const payload = {
        topic: $('#quizTopic').value.trim(),
        count: Number($('#quizCount').value || 5),
      };
      const disc = $('#quizDiscipline').value;
      if (disc) payload.discipline = disc;
      const res = await api('/api/quiz', { method: 'POST', body: payload });
      renderAnswerResult(out, res, 'Вопросы готовы');
    } catch (err) {
      out.innerHTML = `<div class="empty-state"><p class="empty-state__title">Не удалось собрать вопросы</p><p class="empty-state__text">${escapeHtml(err.message)}</p></div>`;
      if (!(err instanceof OfflineError)) toast(err.message, 'error');
    } finally {
      btn.disabled = false;
    }
  }

  function renderAnswerResult(container, res, okLabel) {
    const text = res?.answer || '';
    const sources = res?.sources || [];

    const badges = [];
    if (res?.refused) badges.push('<span class="badge badge--warn">Недостаточно данных</span>');
    else badges.push(`<span class="badge badge--ok">${escapeHtml(okLabel)}</span>`);
    if (res?.provider) badges.push(`<span class="badge badge--soft">${escapeHtml(res.provider)}</span>`);
    if (res?.elapsed_ms) badges.push(`<span class="badge">${Math.round(res.elapsed_ms)} мс</span>`);

    let sourcesBlock = '';
    if (sources.length) {
      sourcesBlock = `<div class="result-sources">${sources.map((s, i) => {
        const n = s.n || (i + 1);
        const nameSrc = s.source || 'Источник';
        const section = s.section ? ` · ${escapeHtml(s.section)}` : '';
        const page = s.page ? ` · стр. ${escapeHtml(String(s.page))}` : '';
        const quote = s.snippet || '';
        return `<div class="result-source">
          <div class="result-source__head">
            <span class="result-source__n">[${n}]</span>
            <span class="result-source__name">${escapeHtml(nameSrc)}</span>
            <span class="result-source__meta">${section}${page}</span>
          </div>
          ${quote ? `<div class="result-source__text">${escapeHtml(String(quote).slice(0, 320))}${String(quote).length > 320 ? '…' : ''}</div>` : ''}
        </div>`;
      }).join('')}</div>`;
    }

    container.innerHTML = `<div class="answer">${renderMarkdown(text)}</div><div class="result-meta">${badges.join('')}</div>${sourcesBlock}`;
  }

  // -------------------- Knowledge / upload --------------------
  async function handleFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    const queue = $('#uploadQueue');

    for (const file of files) {
      const item = document.createElement('div');
      item.className = 'upload-item';
      item.innerHTML = `<span class="upload-item__name">${escapeHtml(file.name)}</span><span class="upload-item__status">загрузка…</span>`;
      queue.appendChild(item);
      const status = item.querySelector('.upload-item__status');

      try {
        const form = new FormData();
        form.append('files', file);
        const res = await api('/api/ingest', { method: 'POST', body: form });
        status.textContent = 'готово';
        status.style.color = '#2F8F73';
        const report = res?.report || res;
        if (report?.errors?.length) toast(`${file.name}: ${report.errors[0]}`, 'warn', 4500);
      } catch (e) {
        status.textContent = 'ошибка';
        status.style.color = '#D96666';
        if (!(e instanceof OfflineError)) toast(`${file.name}: ${e.message}`, 'error', 5000);
      }
    }

    await refreshKnowledge();
    await loadHealth();
  }

  async function loadDemo() {
    const btn = $('#kbDemoBtn');
    btn.disabled = true;
    btn.textContent = 'Загрузка…';
    try {
      await api('/api/demo', { method: 'POST' });
      toast('Демо-данные загружены', 'success');
      await refreshKnowledge();
      await loadHealth();
    } catch (e) {
      if (!(e instanceof OfflineError)) toast(e.message, 'error');
    } finally {
      btn.disabled = false;
      btn.textContent = 'Демо-данные';
    }
  }

  async function resetIndex() {
    const ok = await confirmDialog('Сбросить базу знаний?', 'Индекс и загруженные документы будут удалены. Это действие нельзя отменить.');
    if (!ok) return;
    try {
      await api('/api/reset', { method: 'POST' });
      toast('База знаний очищена', 'success');
      state.documents = [];
      state.disciplines = [];
      await refreshKnowledge();
      await loadHealth();
    } catch (e) {
      if (!(e instanceof OfflineError)) toast(e.message, 'error');
    }
  }

  // -------------------- Personal: loaders --------------------
  function setUserId(id) {
    state.userId = id || null;
    if (id) localStorage.setItem('mentor_user_id', String(id));
    else localStorage.removeItem('mentor_user_id');
  }

  async function loadUser() {
    if (!state.userId) {
      state.user = null;
      renderUser();
      return null;
    }
    try {
      state.user = await api(`/api/users/${state.userId}`);
      renderUser();
      return state.user;
    } catch (e) {
      if (e.status === 404) {
        state.user = null;
        setUserId(null);
        renderUser();
      }
      return null;
    }
  }

  async function loadGoals() {
    if (!state.userId) {
      state.goals = [];
      renderGoals();
      return [];
    }
    try {
      const d = await api(`/api/users/${state.userId}/goals`);
      state.goals = d?.items || [];
      renderGoals();
      fillGoalSelect();
      return state.goals;
    } catch {
      state.goals = [];
      renderGoals();
      return [];
    }
  }

  async function loadTasks() {
    if (!state.userId) {
      state.tasks = [];
      renderTasks();
      return [];
    }
    try {
      const d = await api(`/api/users/${state.userId}/tasks`);
      state.tasks = d?.items || [];
      renderTasks();
      return state.tasks;
    } catch {
      state.tasks = [];
      renderTasks();
      return [];
    }
  }

  async function loadSchedule() {
    if (!state.userId) {
      state.schedule = [];
      renderSchedule();
      return [];
    }
    try {
      const d = await api(`/api/users/${state.userId}/schedule`);
      state.schedule = d?.items || [];
      renderSchedule();
      return state.schedule;
    } catch {
      state.schedule = [];
      renderSchedule();
      return [];
    }
  }

  async function loadProgress() {
    if (!state.userId) {
      state.progress = null;
      renderProgress();
      return null;
    }
    try {
      state.progress = await api(`/api/users/${state.userId}/progress`);
      renderProgress();
      return state.progress;
    } catch {
      state.progress = null;
      renderProgress();
      return null;
    }
  }

  async function refreshPersonal() {
    await loadUser();
    if (state.userId) {
      await Promise.allSettled([loadGoals(), loadTasks(), loadSchedule(), loadProgress()]);
    } else {
      renderGoals();
      renderTasks();
      renderSchedule();
      renderProgress();
    }
  }

  // -------------------- Personal: render --------------------
  function renderUser() {
    const name = state.user?.display_name || 'Гость';
    const sub = state.user
      ? [state.user.specialty, state.user.study_year ? `${state.user.study_year} курс` : null].filter(Boolean).join(' · ') || 'Профиль активен'
      : 'Профиль и прогресс';

    $('#userName').textContent = name;
    $('#userSub').textContent = sub;
    $('#userAvatar').textContent = initials(name);

    $('#profileName').textContent = name;
    $('#profileMeta').textContent = state.user
      ? [state.user.university, state.user.specialty, state.user.study_year ? `${state.user.study_year} курс` : null].filter(Boolean).join(' · ')
      : 'Создайте профиль, чтобы наставник учитывал ваши цели и прогресс';
    $('#profileAvatar').textContent = initials(name);
  }

  function renderProgress() {
    const p = state.progress;
    const xp = p?.xp ?? state.user?.xp ?? 0;
    const level = p?.level ?? (Math.floor(xp / 100) + 1);
    const inLevel = p?.xp_in_level ?? (xp % 100);

    $('#levelNum').textContent = level;
    $('#xpNum').textContent = xp;
    $('#xpBar').style.width = `${Math.min(100, Math.max(0, inLevel))}%`;
    $('#xpHint').textContent = `${inLevel} / 100 до следующего уровня`;

    $('#pStatDone').textContent = p?.completed_tasks ?? 0;
    $('#pStatTotal').textContent = p?.total_tasks ?? 0;
    $('#pStatRate').textContent = `${p?.completion_rate ?? 0}%`;

    const achievements = p?.achievements || [];
    const box = $('#achievementsList');
    box.innerHTML = achievements.map((a) => `
      <span class="achievement" title="${escapeHtml(a.description || '')}">★ ${escapeHtml(a.title || a.code)}</span>
    `).join('');
  }

  function renderGoals() {
    const box = $('#goalsList');
    const list = state.goals || [];
    if (!state.userId) {
      box.innerHTML = '<div class="empty-hint">Войдите в профиль, чтобы добавлять цели.</div>';
      return;
    }
    if (!list.length) {
      box.innerHTML = '<div class="empty-hint">Добавьте цель, чтобы наставник понимал ваш фокус.</div>';
      return;
    }
    box.innerHTML = list.map((g) => {
      const pr = { 1: ['Низкий', 'badge'], 2: ['Средний', 'badge badge--soft'], 3: ['Высокий', 'badge badge--warn'] }[g.priority] || ['Обычный', 'badge'];
      return `<div class="goal-item">
        <div class="goal-item__top">
          <div style="min-width:0">
            <div class="goal-item__title">${escapeHtml(g.title)}</div>
            ${g.description ? `<div class="goal-item__desc">${escapeHtml(g.description)}</div>` : ''}
          </div>
          <button class="goal-item__del" data-del-goal="${g.id}" aria-label="Удалить цель" title="Удалить">
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M18 6 6 18M6 6l12 12"/></svg>
          </button>
        </div>
        <div class="goal-item__meta">
          <span class="${pr[1]}">${pr[0]} приоритет</span>
          ${g.target_date ? `<span class="badge">до ${escapeHtml(fmtDate(g.target_date))}</span>` : ''}
        </div>
      </div>`;
    }).join('');
  }

  function fillGoalSelect() {
    const sel = $('#taskGoal');
    if (!sel) return;
    const prev = sel.value;
    sel.innerHTML = '<option value="">Без цели</option>' + (state.goals || []).map((g) =>
      `<option value="${g.id}">${escapeHtml(g.title)}</option>`
    ).join('');
    if (prev) sel.value = prev;
  }

  function taskItemHtml(t) {
    const done = t.status === 'completed';
    const xp = (t.difficulty || 1) * 10;
    const due = t.due_date ? fmtDateShort(t.due_date) : null;
    return `<div class="task-item">
      <button class="task-item__check ${done ? 'is-done' : ''}" data-complete-task="${t.id}" aria-label="${done ? 'Выполнено' : 'Отметить выполненным'}" ${done ? 'disabled' : ''}>
        ${done ? '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2"><path d="m5 12 4 4 10-10"/></svg>' : ''}
      </button>
      <div class="task-item__body">
        <div class="task-item__title ${done ? 'is-done' : ''}">${escapeHtml(t.title)}</div>
        <div class="task-item__meta">
          ${due ? `<span>${escapeHtml(due)}</span>` : ''}
          ${t.planned_minutes ? `<span>${t.planned_minutes} мин</span>` : ''}
        </div>
      </div>
      <span class="task-item__xp">+${xp} XP</span>
    </div>`;
  }

  function renderTasks() {
    const box = $('#tasksList');
    if (!state.userId) {
      box.innerHTML = '<div class="empty-hint">Войдите в профиль, чтобы добавлять задачи.</div>';
      return;
    }
    let list = state.tasks || [];
    if (state.taskFilter !== 'all') list = list.filter((t) => t.status === state.taskFilter);
    list = [...list].sort((a, b) => {
      const ad = a.status === 'completed' ? 1 : 0;
      const bd = b.status === 'completed' ? 1 : 0;
      if (ad !== bd) return ad - bd;
      return String(a.due_date || '9999').localeCompare(String(b.due_date || '9999'));
    });
    if (!list.length) {
      box.innerHTML = '<div class="empty-hint">Задач в этом фильтре нет.</div>';
      return;
    }
    box.innerHTML = list.map(taskItemHtml).join('');
  }

  function renderSchedule() {
    const box = $('#scheduleList');
    if (!state.userId) {
      box.innerHTML = '<div class="empty-hint">Войдите в профиль, чтобы добавить расписание.</div>';
      return;
    }
    const items = [...(state.schedule || [])].sort((a, b) => (a.weekday - b.weekday) || String(a.start_time).localeCompare(String(b.start_time)));
    if (!items.length) {
      box.innerHTML = '<div class="empty-hint">Расписание пустое. Добавьте занятие или импортируйте .ics.</div>';
      return;
    }
    box.innerHTML = items.map((s) => `
      <div class="schedule-card">
        <div class="schedule-card__top">
          <span class="schedule-card__day">${escapeHtml(dayName(s.weekday))}</span>
          <div style="display:flex;align-items:center;gap:7px;">
            <span class="schedule-card__time">${escapeHtml(s.start_time || '')}–${escapeHtml(s.end_time || '')}</span>
            <button class="schedule-card__del" data-del-schedule="${s.id}" aria-label="Удалить" title="Удалить">
              <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M18 6 6 18M6 6l12 12"/></svg>
            </button>
          </div>
        </div>
        <div class="schedule-card__title">${escapeHtml(s.subject || 'Занятие')}</div>
        <div class="schedule-card__meta">
          ${escapeHtml(s.lesson_type || 'Занятие')}${s.room ? ` · ауд. ${escapeHtml(s.room)}` : ''}${s.teacher ? `<br>${escapeHtml(s.teacher)}` : ''}
        </div>
      </div>
    `).join('');
  }

  // -------------------- Personal: actions --------------------
  function knownUsers() {
    try { return JSON.parse(localStorage.getItem('mentor_known_users') || '[]'); } catch { return []; }
  }

  function rememberUser(u) {
    if (!u || !u.id) return;
    const list = knownUsers().filter((x) => x.id !== u.id);
    list.unshift({ id: u.id, display_name: u.display_name, specialty: u.specialty, study_year: u.study_year });
    localStorage.setItem('mentor_known_users', JSON.stringify(list.slice(0, 8)));
  }

  function renderUserList() {
    const box = $('#userList');
    const list = knownUsers();
    if (!list.length) {
      box.innerHTML = '<div class="empty-hint">Сохранённых профилей пока нет.</div>';
      return;
    }
    box.innerHTML = list.map((u) => `
      <button type="button" class="user-list__item" data-pick-user="${u.id}">
        <span class="user-list__avatar">${escapeHtml(initials(u.display_name))}</span>
        <span style="min-width:0">
          <div class="user-list__name">${escapeHtml(u.display_name || 'Студент')}</div>
          <div class="user-list__meta">${escapeHtml([u.specialty, u.study_year ? `${u.study_year} курс` : null].filter(Boolean).join(' · ') || 'Профиль')}</div>
        </span>
      </button>
    `).join('');
  }

  async function createUser(e) {
    e?.preventDefault();
    const name = $('#userNameInput').value.trim();
    if (!name) return;
    try {
      const user = await api('/api/users', {
        method: 'POST',
        body: {
          display_name: name,
          university: $('#userUniInput').value.trim() || 'УрФУ',
          specialty: $('#userSpecInput').value.trim() || null,
          study_year: Number($('#userYearInput').value || 1),
        },
      });
      setUserId(user.id);
      state.user = user;
      rememberUser(user);
      closeUserModal();
      renderUser();
      await refreshPersonal();
      toast(`Профиль создан: ${user.display_name}`, 'success');
    } catch (err) {
      if (!(err instanceof OfflineError)) toast(err.message, 'error');
    }
  }

  async function pickUser(id) {
    setUserId(Number(id));
    await loadUser();
    if (state.user) {
      rememberUser(state.user);
      closeUserModal();
      await refreshPersonal();
      toast(`Профиль: ${state.user.display_name}`, 'success');
    } else {
      toast('Не удалось загрузить профиль', 'error');
    }
  }

  function openUserModal() {
    renderUserList();
    $('#userModal').classList.add('is-open');
    $('#userModal').setAttribute('aria-hidden', 'false');
  }

  function closeUserModal() {
    $('#userModal').classList.remove('is-open');
    $('#userModal').setAttribute('aria-hidden', 'true');
  }

  async function createGoal(e) {
    e?.preventDefault();
    if (!state.userId) { openUserModal(); return; }
    const title = $('#goalTitle').value.trim();
    if (!title) return;
    try {
      await api(`/api/users/${state.userId}/goals`, {
        method: 'POST',
        body: {
          title,
          description: $('#goalDesc').value.trim(),
          target_date: $('#goalDate').value || null,
          priority: Number($('#goalPriority').value || 2),
        },
      });
      $('#goalForm').reset();
      $('#goalForm').classList.add('is-hidden');
      await loadGoals();
      toast('Цель добавлена', 'success');
    } catch (err) {
      if (!(err instanceof OfflineError)) toast(err.message, 'error');
    }
  }

  async function deleteGoal(id) {
    try {
      await api(`/api/goals/${id}`, { method: 'DELETE' });
      await loadGoals();
      toast('Цель удалена');
    } catch (err) {
      if (!(err instanceof OfflineError)) toast(err.message, 'error');
    }
  }

  async function createTask(e) {
    e?.preventDefault();
    if (!state.userId) { openUserModal(); return; }
    const title = $('#taskTitle').value.trim();
    if (!title) return;
    const goalVal = $('#taskGoal').value;
    try {
      await api(`/api/users/${state.userId}/tasks`, {
        method: 'POST',
        body: {
          title,
          goal_id: goalVal ? Number(goalVal) : null,
          due_date: $('#taskDue').value || null,
          planned_minutes: Number($('#taskMinutes').value || 30),
          difficulty: Number($('#taskDifficulty').value || 1),
          priority: 2,
        },
      });
      $('#taskForm').reset();
      $('#taskMinutes').value = 30;
      $('#taskForm').classList.add('is-hidden');
      await loadTasks();
      toast('Задача добавлена', 'success');
    } catch (err) {
      if (!(err instanceof OfflineError)) toast(err.message, 'error');
    }
  }

  async function completeTask(id) {
    if (!state.userId) return;
    try {
      const res = await api(`/api/tasks/${id}/complete`, { method: 'POST' });
      await Promise.allSettled([loadTasks(), loadProgress()]);
      if (res?.xp_earned) toast(`+${res.xp_earned} XP за задачу`, 'success');
      if (res?.new_achievements?.length) toast(`Достижение: ${res.new_achievements.join(', ')}`, 'success', 4200);
    } catch (err) {
      if (!(err instanceof OfflineError)) toast(err.message, 'error');
    }
  }

  async function createSchedule(e) {
    e?.preventDefault();
    if (!state.userId) { openUserModal(); return; }
    try {
      await api(`/api/users/${state.userId}/schedule`, {
        method: 'POST',
        body: {
          subject: $('#schSubject').value.trim(),
          lesson_type: $('#schType').value,
          weekday: Number($('#schWeekday').value),
          start_time: $('#schStart').value,
          end_time: $('#schEnd').value,
          room: $('#schRoom').value.trim() || null,
          teacher: $('#schTeacher').value.trim() || null,
        },
      });
      $('#scheduleForm').reset();
      $('#schStart').value = '09:00';
      $('#schEnd').value = '10:30';
      $('#scheduleForm').classList.add('is-hidden');
      await loadSchedule();
      toast('Занятие добавлено', 'success');
    } catch (err) {
      if (!(err instanceof OfflineError)) toast(err.message, 'error');
    }
  }

  async function deleteScheduleItem(id) {
    try {
      await api(`/api/users/${state.userId}/schedule/${id}`, { method: 'DELETE' });
      await loadSchedule();
      toast('Занятие удалено');
    } catch (err) {
      if (!(err instanceof OfflineError)) toast(err.message, 'error');
    }
  }

  async function importIcs(file) {
    if (!state.userId) { openUserModal(); return; }
    if (!file) return;
    try {
      const form = new FormData();
      form.append('file', file);
      const res = await api(`/api/users/${state.userId}/schedule/import`, { method: 'POST', body: form });
      await loadSchedule();
      toast(res?.message || `Импортировано: ${res?.imported ?? 0}, обновлено: ${res?.updated ?? 0}`, 'success', 4500);
    } catch (err) {
      if (!(err instanceof OfflineError)) toast(err.message, 'error', 5000);
    }
  }

  // -------------------- Confirm dialog --------------------
  function confirmDialog(title, text) {
    return new Promise((resolve) => {
      $('#confirmTitle').textContent = title;
      $('#confirmText').textContent = text || '';
      $('#confirmModal').classList.add('is-open');
      state.confirm = resolve;
    });
  }

  function closeConfirm(result) {
    $('#confirmModal').classList.remove('is-open');
    if (state.confirm) { state.confirm(result); state.confirm = null; }
  }

  // -------------------- Events --------------------
  function bindEvents() {
    document.addEventListener('click', (e) => {
      const routeBtn = e.target.closest('[data-route]');
      if (routeBtn) {
        e.preventDefault();
        setRoute(routeBtn.dataset.route, { studyTab: routeBtn.dataset.studyTab });
      }
    });

    window.addEventListener('hashchange', () => {
      const r = routeFromHash();
      if (r !== state.route) setRoute(r, { push: false });
    });

    $('#menuBtn').addEventListener('click', openSidebar);
    $('#sidebarClose').addEventListener('click', closeSidebar);
    $('#sidebarOverlay').addEventListener('click', closeSidebar);

    // user card / modal
    $('#userCard').addEventListener('click', () => {
      if (!state.userId) openUserModal();
      else setRoute('profile');
    });
    $('#logoutBtn').addEventListener('click', openUserModal);
    $('#userModalClose').addEventListener('click', closeUserModal);
    $('#userModalBackdrop').addEventListener('click', closeUserModal);
    $('#userSkipBtn').addEventListener('click', closeUserModal);
    $('#userForm').addEventListener('submit', createUser);
    document.addEventListener('click', (e) => {
      const pick = e.target.closest('[data-pick-user]');
      if (pick) pickUser(pick.dataset.pickUser);
    });

    // confirm
    $('#confirmCancel').addEventListener('click', () => closeConfirm(false));
    $('#confirmBackdrop').addEventListener('click', () => closeConfirm(false));
    $('#confirmOk').addEventListener('click', () => closeConfirm(true));

    // offline retry
    $('#offlineRetry').addEventListener('click', async () => {
      const h = await loadHealth();
      if (h) {
        setOffline(false);
        await Promise.allSettled([loadStats(), loadDisciplines(), loadDocuments()]);
        toast('Связь восстановлена', 'success');
      }
    });

    // study tabs
    $$('#studyTabs .segmented__btn').forEach((btn) => {
      btn.addEventListener('click', () => setStudyTab(btn.dataset.studyTab));
    });

    // chat
    $('#chatForm').addEventListener('submit', (e) => { e.preventDefault(); sendChat($('#chatInput').value); });
    $('#chatInput').addEventListener('input', (e) => autoGrow(e.target));
    $('#chatInput').addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendChat($('#chatInput').value); }
    });
    $('#chatClearBtn').addEventListener('click', clearChat);
    document.addEventListener('click', (e) => {
      const ask = e.target.closest('[data-ask]');
      if (ask) { setRoute('chat'); sendChat(ask.dataset.ask); }
      const toggle = e.target.closest('[data-toggle-sources]');
      if (toggle) {
        const list = toggle.parentElement.querySelector('.sources__list');
        if (list) list.classList.toggle('is-hidden');
      }
    });

    // plan
    $('#planForm').addEventListener('submit', runPlan);
    $$('#planDays .segmented__btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        $$('#planDays .segmented__btn').forEach((b) => b.classList.remove('is-active'));
        btn.classList.add('is-active');
        state.planDays = Number(btn.dataset.days || 14);
      });
    });

    // quiz
    $('#quizForm').addEventListener('submit', runQuiz);
    $('#quizCount').addEventListener('input', (e) => { $('#quizCountValue').textContent = e.target.value; });

    // knowledge
    $('#openUploadBtn').addEventListener('click', () => { setRoute('knowledge'); setTimeout(() => $('#fileInput').click(), 220); });
    $('#uploadZone').addEventListener('click', () => $('#fileInput').click());
    $('#uploadZone').addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); $('#fileInput').click(); }
    });
    $('#fileInput').addEventListener('change', (e) => { handleFiles(e.target.files); e.target.value = ''; });
    $('#uploadZone').addEventListener('dragover', (e) => { e.preventDefault(); $('#uploadZone').classList.add('dragover'); });
    $('#uploadZone').addEventListener('dragleave', () => $('#uploadZone').classList.remove('dragover'));
    $('#uploadZone').addEventListener('drop', (e) => {
      e.preventDefault();
      $('#uploadZone').classList.remove('dragover');
      handleFiles(e.dataTransfer.files);
    });
    $('#kbDemoBtn').addEventListener('click', loadDemo);
    $('#kbResetBtn').addEventListener('click', resetIndex);

    // profile tabs
    $$('#profileTabs .segmented__btn').forEach((btn) => {
      btn.addEventListener('click', () => setProfileTab(btn.dataset.profileTab));
    });

    // goals
    $('#addGoalBtn').addEventListener('click', () => {
      if (!state.userId) return openUserModal();
      $('#goalForm').classList.toggle('is-hidden');
    });
    $('#goalCancelBtn').addEventListener('click', () => { $('#goalForm').classList.add('is-hidden'); $('#goalForm').reset(); });
    $('#goalForm').addEventListener('submit', createGoal);
    document.addEventListener('click', (e) => {
      const del = e.target.closest('[data-del-goal]');
      if (del) deleteGoal(Number(del.dataset.delGoal));
    });

    // tasks
    $('#addTaskBtn').addEventListener('click', () => {
      if (!state.userId) return openUserModal();
      $('#taskForm').classList.toggle('is-hidden');
    });
    $('#taskCancelBtn').addEventListener('click', () => { $('#taskForm').classList.add('is-hidden'); $('#taskForm').reset(); });
    $('#taskForm').addEventListener('submit', createTask);
    document.addEventListener('click', (e) => {
      const done = e.target.closest('[data-complete-task]');
      if (done && !done.disabled) completeTask(Number(done.dataset.completeTask));
    });
    $$('.filter-chip[data-task-filter]').forEach((btn) => {
      btn.addEventListener('click', () => {
        $$('.filter-chip[data-task-filter]').forEach((b) => b.classList.remove('is-active'));
        btn.classList.add('is-active');
        state.taskFilter = btn.dataset.taskFilter;
        renderTasks();
      });
    });

    // schedule
    $('#addScheduleBtn').addEventListener('click', () => {
      if (!state.userId) return openUserModal();
      $('#scheduleForm').classList.toggle('is-hidden');
    });
    $('#scheduleCancelBtn').addEventListener('click', () => { $('#scheduleForm').classList.add('is-hidden'); $('#scheduleForm').reset(); });
    $('#scheduleForm').addEventListener('submit', createSchedule);
    $('#icsInput').addEventListener('change', (e) => { importIcs(e.target.files?.[0]); e.target.value = ''; });
    document.addEventListener('click', (e) => {
      const del = e.target.closest('[data-del-schedule]');
      if (del) deleteScheduleItem(Number(del.dataset.delSchedule));
    });
  }

  // -------------------- Init --------------------
  async function init() {
    bindEvents();

    const r = routeFromHash();
    state.route = r;
    $$('.view').forEach((v) => v.classList.toggle('is-active', v.id === `view-${r}`));
    $$('.nav__item[data-route]').forEach((btn) => btn.classList.toggle('is-active', btn.dataset.route === r));
    $('#pageTitle').textContent = ROUTE_META[r].title;
    $('#pageEyebrow').textContent = ROUTE_META[r].eyebrow;

    if (location.protocol === 'file:') setOffline(true);

    const health = await loadHealth();
    if (health) {
      await Promise.allSettled([loadStats(), loadDisciplines(), loadDocuments()]);
    }

    if (state.userId) {
      await loadUser();
      if (state.user) {
        rememberUser(state.user);
        await Promise.allSettled([loadGoals(), loadTasks(), loadSchedule(), loadProgress()]);
      }
    }
    renderUser();
    renderProgress();
    renderStats();

    if (state.route === 'profile') refreshPersonal();
    if (state.route === 'knowledge') refreshKnowledge();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
