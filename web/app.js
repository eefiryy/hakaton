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
    profileTab: 'goals',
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
    chatMode: 'answer',
    confirm: null,
    week: null,
    streak: 0,
    lastQuiz: null,
  };

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const WEEKDAYS = ['Понедельник', 'Вторник', 'Среда', 'Четверг', 'Пятница', 'Суббота', 'Воскресенье'];
  const WEEKDAYS_SHORT = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];

  const LIFE_AREAS = ['Учёба', 'Карьера', 'Здоровье', 'Отношения', 'Хобби', 'Финансы', 'Личное развитие'];

  const CHALLENGES = [
    'Откройте рабочую программу и выпишите 3 темы, которые вызывают вопросы.',
    'Пройдите проверочную работу по одной теме.',
    'Сделайте одну задачу из плана — даже 15 минут считаются.',
    'Объясните вслух одну тему так, будто рассказываете одногруппнику.',
    'Перечитайте конспект последней лекции и выделите 3 главные мысли.',
    'Разбейте одну большую задачу на 3 маленьких шага.',
    'Закройте конспект и выпишите по памяти 5 понятий из последней темы.',
  ];

  const STUDY_BLOCKS = [
    {
      id: 'lecture',
      ico: '🎓',
      title: 'На лекции',
      sub: 'Не записывайте всё подряд — фиксируйте структуру и вопросы.',
      items: [
        'До лекции: просмотрите тему и выпишите 2 вопроса.',
        'На лекции: записывайте тезисы, а не каждое слово.',
        'Помечайте непонятное знаком «?» и разберите после.',
        'В конце: сформулируйте 3 главные мысли.',
      ],
    },
    {
      id: 'practice',
      ico: '🛠️',
      title: 'На практике',
      sub: 'Цель — не списать, а понять, где ломается решение.',
      items: [
        'Разберите условие: что дано и что нужно найти.',
        'Сначала решите маленький пример вручную.',
        'Если ошибка — зафиксируйте, на каком шаге она возникла.',
        'После: перескажите решение вслух или в 3 предложениях.',
      ],
    },
    {
      id: 'homework',
      ico: '🧩',
      title: 'Домашка',
      sub: 'Начинайте с самого маленького шага на 15 минут.',
      items: [
        'Разбейте задание на шаги по 15–30 минут.',
        'Сначала сделайте самый понятный шаг.',
        'Не поняли — сформулируйте конкретный вопрос, а не «не получается».',
        'Проверьте результат по критериям из документа.',
      ],
    },
    {
      id: 'repeat',
      ico: '🔁',
      title: 'Повторение',
      sub: 'Память любит интервалы, а не ночь перед экзаменом.',
      items: [
        'Повторите тему через 1 день, 3 дня и неделю.',
        'Закройте конспект и расскажите тему по памяти.',
        'Смешивайте темы, а не зубрите один блок подряд.',
        'Отмечайте темы, где ошиблись, — их повторяйте чаще.',
      ],
    },
  ];

  const STUDY_TIPS = [
    'Совет дня: перед учёбой уберите телефон в другую комнату на 25 минут — это честнее силы воли.',
    'Совет дня: после лекции потратьте 5 минут и запишите 3 главные мысли, пока не забыли.',
    'Совет дня: если не хочется начинать, договоритесь с собой на 10 минут. Обычно дальше идёт легче.',
    'Совет дня: объясните тему одногруппнику. Если не получается — вы нашли место, где нужно разобраться.',
    'Совет дня: планируйте отдых так же серьёзно, как задачи. Он тоже часть плана.',
    'Совет дня: начните с самой сложной задачи, пока голова свежая, а не с самой приятной.',
    'Совет дня: перед сессией важнее сон, чем ещё одна ночь конспектов.',
  ];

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

  function pad2(n) {
    return String(n).padStart(2, '0');
  }

  function localDate(d = new Date()) {
    return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
  }

  function addDays(d, n) {
    const x = new Date(d);
    x.setDate(x.getDate() + n);
    return x;
  }

  function startOfWeek(date = new Date()) {
    const d = new Date(date);
    const day = (d.getDay() + 6) % 7;
    d.setDate(d.getDate() - day);
    d.setHours(0, 0, 0, 0);
    return d;
  }

  function dayOfYear() {
    const now = new Date();
    const start = new Date(now.getFullYear(), 0, 0);
    return Math.floor((now - start) / 86400000);
  }

  function plural(n, one, few, many) {
    const abs = Math.abs(Number(n)) % 100;
    const last = abs % 10;
    if (abs > 10 && abs < 20) return many;
    if (last > 1 && last < 5) return few;
    if (last === 1) return one;
    return many;
  }

  function tasksWord(n) {
    return plural(n, 'задача', 'задачи', 'задач');
  }

  function daysWord(n) {
    return plural(n, 'день', 'дня', 'дней');
  }

  function personalKey(name) {
    return `mentor_${name}_${state.userId || 'guest'}`;
  }

  function loadStore(name, fallback) {
    try {
      const raw = localStorage.getItem(personalKey(name));
      return raw === null ? fallback : JSON.parse(raw);
    } catch {
      return fallback;
    }
  }

  function saveStore(name, value) {
    try {
      localStorage.setItem(personalKey(name), JSON.stringify(value));
    } catch {
      /* ignore quota / private mode */
    }
  }

  function splitQuizText(text) {
    const marker = '### Ответы и пояснения';
    const index = text.indexOf(marker);
    if (index >= 0) {
      return {
        questions: text.slice(0, index).trim(),
        answers: text.slice(index).trim(),
      };
    }

    // GigaChat иногда пишет «**Ответ:**» прямо внутри вопроса.
    const parts = text.split(/(?=^##\s*Вопрос\s*\d+)/im);
    const questions = [];
    const answers = [];
    for (const part of parts) {
      const block = part.trim();
      if (!/^##\s*Вопрос/i.test(block)) continue;
      const head = block.match(/^##\s*Вопрос[^\n]*/i);
      const header = head ? head[0] : '';
      const rest = head ? block.slice(header.length) : block;
      const answerMatch = rest.match(/\*\*Ответ:?\*\*/i);
      if (answerMatch) {
        const at = answerMatch.index;
        questions.push(`${header}\n${rest.slice(0, at).trim()}`);
        answers.push(`${header}\n${rest.slice(at).replace(/^\*\*Ответ:?\*\*\s*/i, '').trim()}`);
      } else {
        questions.push(block);
      }
    }
    if (questions.length && answers.length) {
      return {
        questions: questions.join('\n\n'),
        answers: ['### Ответы и пояснения', ...answers].join('\n\n'),
      };
    }
    return { questions: text, answers: '' };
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

    if (route === 'dashboard') renderDashboard();
    if (route === 'study') renderStudyExtras();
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
    if (!['goals', 'tasks'].includes(tab)) tab = 'goals';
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
    if (meta.provider || meta.elapsed_ms || meta.hints) {
      const badges = [];
      if (meta.refused) badges.push('<span class="badge badge--warn">Нет точного ответа</span>');
      else if (meta.confident === true) badges.push('<span class="badge badge--ok">Найдено в документах</span>');
      if (meta.hints) badges.push('<span class="badge badge--soft">подсказки к ДЗ</span>');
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

  function setChatMode(mode) {
    state.chatMode = mode === 'hints' ? 'hints' : 'answer';
    $$('.chat-mode__btn').forEach((btn) => {
      btn.classList.toggle('is-active', btn.dataset.chatMode === state.chatMode);
    });
    const input = $('#chatInput');
    const hint = $('.composer__hint');
    if (input) {
      input.placeholder = state.chatMode === 'hints'
        ? 'Опишите домашнее задание — наставник задаст наводящие вопросы…'
        : 'Напишите вопрос…';
    }
    if (hint) {
      hint.textContent = state.chatMode === 'hints'
        ? 'Режим подсказок: без готового решения, с наводящими вопросами · Enter — отправить'
        : 'Enter — отправить, Shift+Enter — новая строка';
    }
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
      const hints = state.chatMode === 'hints';
      let prompt = q;
      if (hints) {
        prompt = `${q.slice(0, 1600)}\n\nДействуй как наставник: не давай готовое решение. Задай 2–3 наводящих вопроса, подскажи, с чего начать и в каком разделе документа искать. Если вопрос не по учебным материалам — честно откажись.`;
      }
      const payload = { question: prompt };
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
        hints,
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
      renderQuizResult(out, res, payload.topic, payload.count);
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

  function renderQuizResult(container, res, topic, requested) {
    const quiz = res?.quiz || null;
    const items = Array.isArray(quiz?.items) ? quiz.items : [];
    const fallback = splitQuizText(res?.answer || '');
    const total = items.length;
    state.lastQuiz = { topic: topic || 'без темы', total };

    const badges = [];
    if (res?.refused) badges.push('<span class="badge badge--warn">Недостаточно данных</span>');
    else badges.push('<span class="badge badge--ok">Вопросы готовы</span>');
    if (total) badges.push(`<span class="badge">${total} ${questionsWord(total)}</span>`);
    if (total && requested && requested !== total) {
      badges.push(`<span class="badge badge--warn">запрошено ${requested}</span>`);
    }
    if (res?.provider) badges.push(`<span class="badge badge--soft">${escapeHtml(res.provider)}</span>`);
    if (res?.elapsed_ms) badges.push(`<span class="badge">${Math.round(res.elapsed_ms)} мс</span>`);

    let sourcesBlock = '';
    const sources = res?.sources || [];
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

    let quizBlock = '';
    if (total) {
      const note = quiz?.note ? `<p class="quiz-note">${escapeHtml(quiz.note)}</p>` : '';
      quizBlock = `${note}<div class="quiz-list">${items.map((item, i) => `
        <div class="quiz-card">
          <div class="quiz-card__head">
            <span class="quiz-card__num">${i + 1}</span>
            <div class="quiz-card__q">${renderMarkdown(item.question || '')}</div>
          </div>
          <button class="quiz-card__toggle" type="button" data-quiz-answer="${i}" aria-expanded="false">Показать ответ</button>
          <div class="quiz-card__answer is-hidden" data-quiz-answer-box="${i}">${renderMarkdown(item.answer || 'Ответ не найден в документах.')}</div>
        </div>`).join('')}</div>`;
    } else {
      quizBlock = `<div class="answer">${renderMarkdown(fallback.questions || res?.answer || '')}</div>`;
    }

    const scoreOptions = Array.from({ length: total + 1 }, (_, i) => (
      `<option value="${i}" ${i === total ? 'selected' : ''}>${i} из ${total}</option>`
    )).join('');

    const controls = total ? `
      <div class="quiz-actions">
        <button class="btn btn--ghost btn--sm" type="button" id="quizShowAll">Показать все ответы</button>
        <label class="quiz-score">
          <span>Сколько верно?</span>
          <select id="quizScore" class="select select--sm">${scoreOptions}</select>
        </label>
        <button class="btn btn--primary btn--sm" type="button" id="quizSaveResult">Сохранить результат</button>
      </div>` : (fallback.answers ? `
      <div class="quiz-actions">
        <button class="btn btn--ghost btn--sm" type="button" id="quizShowAnswers">Показать ответы</button>
      </div>
      <div class="quiz-answers is-hidden" id="quizAnswers">${renderMarkdown(fallback.answers)}</div>` : '');

    container.innerHTML = `
      ${quizBlock}
      <div class="result-meta">${badges.join('')}</div>
      ${controls}
      ${sourcesBlock}
    `;
  }

  function questionsWord(n) {
    const mod10 = n % 10;
    const mod100 = n % 100;
    if (mod10 === 1 && mod100 !== 11) return 'вопрос';
    if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return 'вопроса';
    return 'вопросов';
  }

  function getQuizHistory() {
    const list = loadStore('quiz_history', []);
    return Array.isArray(list) ? list : [];
  }

  function computeWeakTopics(history) {
    const groups = {};
    for (const item of history) {
      const key = String(item.topic || 'без темы').trim() || 'без темы';
      if (!groups[key]) groups[key] = { topic: key, correct: 0, total: 0 };
      groups[key].correct += Number(item.correct) || 0;
      groups[key].total += Number(item.total) || 0;
    }
    return Object.values(groups)
      .filter((g) => g.total > 0)
      .map((g) => ({ ...g, ratio: g.correct / g.total }))
      .filter((g) => g.ratio < 0.6)
      .sort((a, b) => a.ratio - b.ratio);
  }

  function saveQuizResult() {
    if (!state.lastQuiz || !state.lastQuiz.total) return;
    if (!state.userId) { openUserModal(); return; }
    const score = Number($('#quizScore')?.value || 0);
    const history = getQuizHistory();
    history.push({
      topic: state.lastQuiz.topic,
      correct: score,
      total: state.lastQuiz.total,
      date: localDate(),
    });
    saveStore('quiz_history', history.slice(-60));
    const btn = $('#quizSaveResult');
    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Сохранено';
    }
    toast('Результат сохранён', 'success');
    renderQuizStats();
    renderProfileBadges();
  }

  function renderQuizStats() {
    const history = getQuizHistory();
    const weak = computeWeakTopics(history);

    const weakBox = $('#weakTopics');
    if (weakBox) {
      weakBox.innerHTML = weak.length
        ? weak.map((item) => `
          <div class="weak-row">
            <span class="weak-row__name">${escapeHtml(item.topic)}</span>
            <span class="weak-row__bar"><span class="weak-row__fill" style="width:${Math.round(item.ratio * 100)}%"></span></span>
            <span class="weak-row__pct">${Math.round(item.ratio * 100)}%</span>
          </div>
        `).join('')
        : '<div class="empty-hint">Пройдите проверочную и сохраните результат — здесь появятся темы, которые стоит повторить.</div>';
    }

    const historyBox = $('#quizHistory');
    if (historyBox) {
      const rows = [...history].reverse().slice(0, 10);
      historyBox.innerHTML = rows.length
        ? rows.map((item) => `
          <div class="quiz-history__row">
            <span class="quiz-history__topic">${escapeHtml(item.topic || 'без темы')}</span>
            <span class="quiz-history__meta">${Number(item.correct) || 0}/${Number(item.total) || 0} · ${escapeHtml(item.date || '')}</span>
          </div>
        `).join('')
        : '<div class="empty-hint">История пуста. Сохранённые проверочные появятся здесь.</div>';
    }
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
      renderWeek();
      return [];
    }
    try {
      const d = await api(`/api/users/${state.userId}/schedule`);
      state.schedule = d?.items || [];
      renderWeek();
      return state.schedule;
    } catch {
      state.schedule = [];
      renderWeek();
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
    updateStreak();
    if (state.userId) {
      await Promise.allSettled([loadGoals(), loadTasks(), loadSchedule(), loadProgress()]);
    } else {
      renderGoals();
      renderTasks();
      renderWeek();
      renderProgress();
    }
    renderPersonalViews();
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

    const streakEl = $('#pStatStreak');
    if (streakEl) streakEl.textContent = state.streak || 0;
    renderProfileBadges();
  }

  // -------------------- Personal: streak, week, focus --------------------
  function updateStreak() {
    if (!state.userId) {
      state.streak = 0;
      return;
    }
    const today = localDate();
    const last = loadStore('last_visit', null);
    let streak = Number(loadStore('streak', 0)) || 0;
    if (last === today) {
      state.streak = streak || 1;
      return;
    }
    const yesterday = localDate(addDays(new Date(), -1));
    streak = last === yesterday ? streak + 1 : 1;
    saveStore('last_visit', today);
    saveStore('streak', streak);
    state.streak = streak;
  }

  function getPlanSettings() {
    const saved = loadStore('plan', {});
    const blocks = Array.isArray(saved?.blocks)
      ? saved.blocks
        .filter((block) => block && block.title)
        .map((block) => ({
          id: String(block.id || `${block.day}-${block.start}-${block.title}`),
          day: Math.min(6, Math.max(0, Number(block.day) || 0)),
          start: String(block.start || '18:00'),
          end: String(block.end || '19:30'),
          title: String(block.title),
        }))
      : [];
    return {
      hours: Number(saved?.hours) > 0 ? Number(saved.hours) : 2,
      rest: Array.isArray(saved?.rest) ? saved.rest.map(Number) : [5, 6],
      blocks,
    };
  }

  function savePlanSettings(settings) {
    saveStore('plan', settings);
  }

  function renderPlanSettings() {
    const settings = getPlanSettings();
    const hours = $('#planHours');
    if (hours) hours.value = settings.hours;

    const restBox = $('#planRestDays');
    if (restBox) {
      restBox.innerHTML = WEEKDAYS_SHORT.map((name, i) => `
        <button type="button" class="filter-chip ${settings.rest.includes(i) ? 'is-active' : ''}" data-plan-rest="${i}">${name}</button>
      `).join('');
    }

    renderBusyList();
  }

  function renderBusyList() {
    const box = $('#busyList');
    if (!box) return;
    const blocks = getPlanSettings().blocks || [];
    box.innerHTML = blocks.length
      ? blocks
        .slice()
        .sort((a, b) => (a.day - b.day) || a.start.localeCompare(b.start))
        .map((block) => `
          <span class="busy-chip">
            <span class="busy-chip__when">${escapeHtml(WEEKDAYS_SHORT[block.day] || '')} · ${escapeHtml(block.start)}–${escapeHtml(block.end)}</span>
            <span class="busy-chip__title">${escapeHtml(block.title)}</span>
            <button type="button" class="busy-chip__del" data-del-busy="${escapeHtml(block.id)}" aria-label="Удалить блок">×</button>
          </span>
        `).join('')
      : '<span class="busy-empty">Пока ничего не добавлено — дни свободны для учёбы.</span>';
  }

  function scheduleForDay(day, dateStr) {
    return (state.schedule || [])
      .filter((item) => {
        if (item.event_date) return String(item.event_date).slice(0, 10) === dateStr;
        return Number(item.weekday) === day;
      })
      .sort((a, b) => String(a.start_time || '').localeCompare(String(b.start_time || '')));
  }

  function timeToMinutes(value) {
    const match = String(value || '').match(/^(\d{1,2}):(\d{2})/);
    return match ? Number(match[1]) * 60 + Number(match[2]) : 0;
  }

  function itemMinutes(start, end) {
    return Math.max(0, timeToMinutes(end) - timeToMinutes(start));
  }

  function dayOccupiedMinutes(day, dateStr, settings = getPlanSettings()) {
    const lessons = scheduleForDay(day, dateStr)
      .reduce((sum, item) => sum + itemMinutes(item.start_time, item.end_time), 0);
    const busy = (settings.blocks || [])
      .filter((block) => Number(block.day) === day)
      .reduce((sum, block) => sum + itemMinutes(block.start, block.end), 0);
    return lessons + busy;
  }

  function dayCapacity(day, dateStr, settings = getPlanSettings()) {
    // «Часов в день» — это нагрузка на самостоятельные задачи.
    // Занятия и блоки «вне учёбы» показываются в расписании дня отдельно.
    return Math.max(30, Math.round(Number(settings.hours || 2) * 60));
  }

  function readWeek() {
    const week = loadStore('week', null);
    if (!week || week.weekStart !== localDate(startOfWeek(new Date()))) return null;
    return week;
  }

  function buildWeek(opts = {}) {
    if (!state.userId) {
      state.week = null;
      if (opts.render !== false) renderWeek();
      return;
    }

    const settings = getPlanSettings();
    const active = (state.tasks || []).filter((t) => t.status !== 'completed');
    const weekStartDate = startOfWeek(new Date());
    const weekStart = localDate(weekStartDate);
    const capacities = {};
    WEEKDAYS_SHORT.forEach((_, day) => {
      capacities[day] = dayCapacity(day, localDate(addDays(weekStartDate, day)), settings);
    });

    if (!active.length) {
      state.week = { weekStart, capacities, assignments: {}, unassigned: [] };
      saveStore('week', state.week);
      if (opts.render !== false) renderWeek();
      if (!opts.silent) toast('Активных задач нет — добавьте маленький шаг', 'info');
      return;
    }

    const workDays = WEEKDAYS_SHORT.map((_, i) => i).filter((day) => !settings.rest.includes(day));
    if (!workDays.length) {
      toast('Оставьте хотя бы один рабочий день', 'warn');
      renderWeek();
      return;
    }

    const sorted = [...active].sort((a, b) => {
      const byPriority = (Number(b.priority) || 2) - (Number(a.priority) || 2);
      if (byPriority) return byPriority;
      return (Number(b.difficulty) || 1) - (Number(a.difficulty) || 1);
    });

    const assignments = {};
    let index = 0;
    for (const day of workDays) {
      let remaining = capacities[day];
      while (index < sorted.length) {
        const task = sorted[index];
        const minutes = Number(task.planned_minutes) || 30;
        if (minutes <= remaining || remaining === capacities[day]) {
          assignments[task.id] = day;
          remaining -= minutes;
          index += 1;
        } else {
          break;
        }
      }
    }

    state.week = {
      weekStart,
      capacities,
      assignments,
      unassigned: sorted.slice(index).map((task) => task.id),
    };
    saveStore('week', state.week);
    if (opts.render !== false) renderWeek();

    if (!opts.silent) {
      const n = Object.keys(assignments).length;
      toast(`Неделя собрана: ${n} ${tasksWord(n)} по дням`, 'success');
    }
  }

  function renderWeek() {
    const board = $('#weekBoard');
    if (!board) return;

    renderBusyList();

    if (!state.userId) {
      board.innerHTML = '<div class="week-empty">Войдите в профиль — и задачи распределятся по дням.</div>';
      const note = $('#weekNote');
      if (note) note.textContent = '';
      return;
    }

    const settings = getPlanSettings();
    const week = state.week || readWeek();
    const assignments = week?.assignments || {};
    const byId = new Map((state.tasks || []).map((task) => [Number(task.id), task]));
    const weekStartDate = startOfWeek(new Date());

    board.innerHTML = WEEKDAYS_SHORT.map((name, day) => {
      const isRest = settings.rest.includes(day);
      const date = addDays(weekStartDate, day);
      const dateStr = localDate(date);
      const dateLabel = date.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' });
      const lessons = scheduleForDay(day, dateStr);
      const busy = (settings.blocks || [])
        .filter((block) => Number(block.day) === day)
        .sort((a, b) => a.start.localeCompare(b.start));
      const dayTasks = Object.entries(assignments)
        .filter(([, value]) => Number(value) === day)
        .map(([id]) => byId.get(Number(id)))
        .filter(Boolean);
      const load = dayTasks.reduce((sum, task) => sum + (Number(task.planned_minutes) || 30), 0);
      const capacity = dayCapacity(day, dateStr, settings);

      const timeline = [
        ...lessons.map((item) => ({ kind: 'lesson', start: item.start_time || '', end: item.end_time || '', item })),
        ...busy.map((block) => ({ kind: 'busy', start: block.start || '', end: block.end || '', item: block })),
      ].sort((a, b) => (timeToMinutes(a.start) - timeToMinutes(b.start)) || (timeToMinutes(a.end) - timeToMinutes(b.end)));

      const timelineHtml = timeline.map((entry) => {
        if (entry.kind === 'lesson') {
          const item = entry.item;
          return `
            <div class="week-lesson">
              <div class="week-lesson__top">
                <span class="week-lesson__time">${escapeHtml(item.start_time || '')}–${escapeHtml(item.end_time || '')}</span>
                <button type="button" class="week-item__del" data-del-schedule="${item.id}" aria-label="Удалить занятие" title="Удалить занятие">×</button>
              </div>
              <div class="week-lesson__title">${escapeHtml(item.subject || 'Занятие')}</div>
              <div class="week-lesson__meta">${escapeHtml(item.lesson_type || 'Занятие')}${item.room ? ` · ауд. ${escapeHtml(item.room)}` : ''}</div>
            </div>
          `;
        }
        const block = entry.item;
        return `
          <div class="week-busy-item">
            <div class="week-busy-item__top">
              <span class="week-busy-item__time">${escapeHtml(block.start)}–${escapeHtml(block.end)}</span>
              <button type="button" class="week-item__del" data-del-busy="${escapeHtml(block.id)}" aria-label="Удалить блок" title="Удалить блок">×</button>
            </div>
            <div class="week-busy-item__title">${escapeHtml(block.title)}</div>
          </div>
        `;
      }).join('');

      const hasAny = timeline.length || dayTasks.length;

      const tasksHtml = dayTasks.map((task) => {
        const done = task.status === 'completed';
        return `
          <div class="week-task ${done ? 'is-done' : ''}">
            <div class="week-task__title">${escapeHtml(task.title)}</div>
            <div class="week-task__meta">
              <span>${Number(task.planned_minutes) || 30} мин</span>
              ${done
                ? '<span class="week-task__done">выполнено</span>'
                : `<button class="week-task__done" type="button" data-complete-task="${task.id}">готово</button>`}
            </div>
          </div>
        `;
      }).join('');

      return `
        <div class="week-day ${isRest ? 'is-rest' : ''}">
          <div class="week-day__head">
            <span>${name} <span class="week-day__date">${dateLabel}</span>${isRest ? ' · отдых' : ''}</span>
            <span class="week-day__load">${isRest ? '—' : `${load}/${capacity} мин`}</span>
          </div>
          <div class="week-day__body">
            ${timeline.length ? `<div class="week-day__label">Расписание</div>${timelineHtml}` : ''}
            ${dayTasks.length ? `<div class="week-day__label">Задачи</div>${tasksHtml}` : ''}
            ${!hasAny ? '<div class="week-day__empty">свободно</div>' : ''}
          </div>
        </div>
      `;
    }).join('');

    const unassigned = (week?.unassigned || [])
      .map((id) => byId.get(Number(id)))
      .filter(Boolean);

    const notes = [];
    if (unassigned.length) {
      notes.push(`Не поместилось: ${unassigned.map((task) => task.title).join(', ')}. Увеличьте часы или сократите задачи.`);
    } else if (!(state.tasks || []).some((task) => task.status !== 'completed')) {
      notes.push('Активных задач нет. Добавьте маленький шаг ниже.');
    } else if (!week) {
      notes.push('Нажмите «Собрать неделю», чтобы распределить задачи по дням.');
    }
    if ((state.schedule || []).length || (settings.blocks || []).length) {
      notes.push('Занятия и дела «вне учёбы» показаны в расписании дней по времени.');
    } else {
      notes.push('Импортируйте .ics или добавьте занятие — пары и дела «вне учёбы» появятся в расписании дней.');
    }
    const note = $('#weekNote');
    if (note) note.textContent = notes.join(' ');
  }

  function renderDashboard() {
    const title = $('#focusTitle');
    const streakEl = $('#focusStreak');
    const grid = $('#focusGrid');
    if (!title || !grid) return;

    if (!state.userId || !state.user) {
      title.textContent = 'Начните с профиля';
      if (streakEl) streakEl.textContent = '';
      grid.innerHTML = `
        <div class="focus-empty">
          <p class="focus-empty__title">Цели, задачи и прогресс живут в профиле</p>
          <p class="focus-empty__text">Создайте профиль или выберите существующий — наставник покажет следующий шаг, цель и серию дней.</p>
          <button class="btn btn--primary btn--sm" type="button" data-focus-profile>Создать или выбрать профиль</button>
        </div>`;
      return;
    }

    const p = state.progress || {};
    title.textContent = `Привет, ${state.user.display_name || 'студент'}. Вот фокус на сегодня.`;
    if (streakEl) {
      streakEl.textContent = `${state.streak} ${daysWord(state.streak)} подряд`;
      streakEl.title = p?.xp ? `${p.xp} XP` : '';
    }

    const active = (state.tasks || [])
      .filter((t) => t.status !== 'completed')
      .sort((a, b) => {
        const ap = Number(a.priority) || 2;
        const bp = Number(b.priority) || 2;
        if (bp !== ap) return bp - ap;
        return String(a.due_date || '9999').localeCompare(String(b.due_date || '9999'));
      });
    const next = active[0];

    const taskHtml = next
      ? `<div class="focus-block__main">${escapeHtml(next.title)}</div>
         <div class="focus-block__meta">${Number(next.planned_minutes) || 30} мин${next.due_date ? ` · до ${escapeHtml(fmtDateShort(next.due_date))}` : ''}</div>
         <div class="focus-actions">
           <button class="btn btn--primary btn--sm" type="button" data-complete-task="${next.id}">Готово</button>
           <button class="btn btn--ghost btn--sm" type="button" data-route="profile" data-profile-tab="tasks">Все задачи</button>
         </div>`
      : `<div class="focus-block__main">${(state.tasks || []).length ? 'Все задачи закрыты.' : 'Задач пока нет.'}</div>
         <div class="focus-block__meta">Маленький шаг на 15–30 минут проще начать.</div>
         <div class="focus-actions">
           <button class="btn btn--ghost btn--sm" type="button" data-route="profile" data-profile-tab="tasks">Добавить задачу</button>
         </div>`;

    const goal = [...(state.goals || [])].sort((a, b) => (Number(b.priority) || 2) - (Number(a.priority) || 2))[0];
    const goalHtml = goal
      ? `<div class="focus-block__main">${escapeHtml(goal.title)}</div>
         <div class="focus-block__meta">${goal.target_date ? `до ${escapeHtml(fmtDate(goal.target_date))}` : 'без срока'} · ${goal.priority === 3 ? 'высокий приоритет' : goal.priority === 1 ? 'низкий приоритет' : 'средний приоритет'}</div>
         <div class="focus-actions">
           <button class="btn btn--ghost btn--sm" type="button" data-route="profile" data-profile-tab="goals">Все цели</button>
         </div>`
      : `<div class="focus-block__main">Цель пока не выбрана</div>
         <div class="focus-block__meta">Сформулируйте цель на 6–12 месяцев — и наставник добавит первый шаг.</div>
         <div class="focus-actions">
           <button class="btn btn--ghost btn--sm" type="button" data-route="profile" data-profile-tab="goals">Поставить цель</button>
         </div>`;

    const challenge = CHALLENGES[dayOfYear() % CHALLENGES.length];
    const done = loadStore('challenge_done', null) === localDate();
    const challengeHtml = `
      <div class="focus-block__main focus-block__main--sm">${escapeHtml(challenge)}</div>
      <div class="focus-actions">
        <button class="btn ${done ? 'btn--ghost' : 'btn--primary'} btn--sm" type="button" data-challenge-btn ${done ? 'disabled' : ''}>
          ${done ? 'Выполнено сегодня' : 'Отметить выполненным'}
        </button>
      </div>`;

    grid.innerHTML = `
      <div class="focus-block">
        <p class="focus-block__label">Следующий шаг</p>
        ${taskHtml}
      </div>
      <div class="focus-block">
        <p class="focus-block__label">Цель</p>
        ${goalHtml}
      </div>
      <div class="focus-block">
        <p class="focus-block__label">Челлендж дня</p>
        ${challengeHtml}
      </div>`;
  }

  function renderProfileBadges() {
    const box = $('#profileBadges');
    if (!box) return;
    if (!state.userId) {
      box.innerHTML = '';
      return;
    }
    const p = state.progress || {};
    const xp = Number(p.xp) || 0;
    const level = Number(p.level) || 1;
    const completed = Number(p.completed_tasks) || 0;
    const history = getQuizHistory();
    const weak = computeWeakTopics(history);

    const badges = [
      { title: 'Цель поставлена', ok: (state.goals || []).length > 0 },
      { title: 'Первый шаг', ok: completed >= 1 },
      { title: '10 задач', ok: completed >= 10 },
      { title: '100 XP', ok: xp >= 100 },
      { title: 'Уровень 3', ok: level >= 3 },
      { title: 'Серия 7 дней', ok: (state.streak || 0) >= 7 },
      { title: '5 проверочных', ok: history.length >= 5 },
      { title: 'Слабые темы найдены', ok: weak.length > 0 },
    ];

    box.innerHTML = [
      '<span class="personal-badges__label">Личные вехи</span>',
      ...badges.map((badge) => (
        `<span class="personal-badge ${badge.ok ? 'is-on' : ''}">${badge.ok ? '✓' : '○'} ${escapeHtml(badge.title)}</span>`
      )),
    ].join('');
  }

  function goalAreasHtml() {
    return LIFE_AREAS.map((area) => (
      `<button type="button" class="filter-chip" data-goal-area="${escapeHtml(area)}">${escapeHtml(area)}</button>`
    )).join('');
  }

  function renderGoalAreas() {
    const box = $('#goalAreas');
    if (box) box.innerHTML = goalAreasHtml();
  }

  function studyState() {
    const today = localDate();
    const saved = loadStore('study', null);
    if (!saved || saved.date !== today) return { date: today, items: {} };
    return { date: today, items: saved.items || {} };
  }

  function renderSkills() {
    const grid = $('#skillsGrid');
    if (!grid) return;
    const saved = studyState();
    grid.innerHTML = STUDY_BLOCKS.map((block) => `
      <div class="skill-card">
        <div class="skill-card__ico" aria-hidden="true">${block.ico}</div>
        <h4 class="skill-card__title">${escapeHtml(block.title)}</h4>
        <p class="skill-card__sub">${escapeHtml(block.sub)}</p>
        <div class="skill-checks">
          ${block.items.map((item, i) => {
            const id = `${block.id}-${i}`;
            const done = !!saved.items[id];
            return `
              <label class="skill-check ${done ? 'is-done' : ''}">
                <input type="checkbox" data-skill-id="${id}" ${done ? 'checked' : ''}>
                <span>${escapeHtml(item)}</span>
              </label>
            `;
          }).join('')}
        </div>
      </div>
    `).join('');

    const tipBox = $('#studyTip');
    if (tipBox) {
      const tip = STUDY_TIPS[dayOfYear() % STUDY_TIPS.length];
      const parts = tip.split(':');
      tipBox.innerHTML = `<b>${escapeHtml(parts[0])}:</b> ${escapeHtml(parts.slice(1).join(':').trim())}`;
    }
  }

  function toggleSkill(id, checked) {
    const saved = studyState();
    if (checked) saved.items[id] = true;
    else delete saved.items[id];
    saveStore('study', saved);
    renderSkills();
  }

  function renderStudyExtras() {
    renderPlanSettings();
    state.week = readWeek();
    if (!state.week && (state.tasks || []).some((t) => t.status !== 'completed')) {
      buildWeek({ silent: true, render: false });
    }
    renderWeek();
    renderSkills();
    renderQuizStats();
  }

  function renderPersonalViews() {
    updateStreak();
    renderPlanSettings();
    state.week = readWeek();
    if (!state.week && (state.tasks || []).some((t) => t.status !== 'completed')) {
      buildWeek({ silent: true, render: false });
    }
    renderDashboard();
    renderGoals();
    renderTasks();
    renderWeek();
    renderSkills();
    renderQuizStats();
    renderProgress();
  }

  function goalDescriptionParts(description) {
    const parts = { areas: '', why: '', result: '' };
    for (const raw of String(description || '').split('\n')) {
      const line = raw.trim();
      if (!line) continue;
      if (/^Сферы:/i.test(line)) parts.areas = line.replace(/^Сферы:\s*/i, '');
      else if (/^Почему важно:/i.test(line)) parts.why = line.replace(/^Почему важно:\s*/i, '');
      else if (/^Измеримый результат:/i.test(line)) parts.result = line.replace(/^Измеримый результат:\s*/i, '');
      else if (!parts.why) parts.why = line;
    }
    return parts;
  }

  function renderGoals() {
    const box = $('#goalsList');
    if (!box) return;
    if (!state.userId) {
      box.innerHTML = '<div class="empty-hint">Войдите в профиль, чтобы добавлять цели.</div>';
      return;
    }
    const goals = state.goals || [];
    const tasks = state.tasks || [];
    if (!goals.length) {
      box.innerHTML = `
        <div class="goal-empty">
          <p class="goal-empty__title">Цель — это то, зачем вы учитесь</p>
          <p class="goal-empty__text">Сформулируйте результат, например «сдать сессию без пересдач». Наставник предложит первый шаг, распределит его по неделе и покажет прогресс.</p>
          <button class="btn btn--primary btn--sm" type="button" id="goalEmptyBtn">Создать первую цель</button>
        </div>`;
      return;
    }

    const cards = goals.map((goal) => {
      const pr = { 1: ['Низкий', 'badge'], 2: ['Средний', 'badge badge--soft'], 3: ['Высокий', 'badge badge--warn'] }[goal.priority] || ['Обычный', 'badge'];
      const parts = goalDescriptionParts(goal.description);
      const steps = tasks
        .filter((task) => Number(task.goal_id) === Number(goal.id))
        .sort((a, b) => (a.status === 'completed' ? 1 : 0) - (b.status === 'completed' ? 1 : 0));
      const done = steps.filter((task) => task.status === 'completed').length;
      const total = steps.length;
      const pct = total ? Math.round((done / total) * 100) : 0;
      const next = steps.find((task) => task.status !== 'completed');

      return `<article class="goal-card">
        <div class="goal-card__head">
          <div class="goal-card__titles">
            <h4 class="goal-card__title">${escapeHtml(goal.title)}</h4>
            <div class="goal-card__meta">
              <span class="${pr[1]}">${pr[0]} приоритет</span>
              ${goal.target_date ? `<span class="badge">до ${escapeHtml(fmtDate(goal.target_date))}</span>` : ''}
              ${parts.areas ? `<span class="badge badge--soft">${escapeHtml(parts.areas)}</span>` : ''}
            </div>
          </div>
          <button class="goal-item__del" data-del-goal="${goal.id}" aria-label="Удалить цель" title="Удалить цель">
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M18 6 6 18M6 6l12 12"/></svg>
          </button>
        </div>
        ${parts.result ? `<p class="goal-card__result"><span>Результат:</span> ${escapeHtml(parts.result)}</p>` : ''}
        ${parts.why ? `<p class="goal-card__why">${escapeHtml(parts.why)}</p>` : ''}
        <div class="goal-progress">
          <div class="goal-progress__line">
            <span>${total ? `${done} из ${total} ${plural(total, 'шаг', 'шага', 'шагов')}` : 'Шагов пока нет'}</span>
            <b>${pct}%</b>
          </div>
          <div class="progress-track"><div class="progress-track__fill" style="width:${pct}%"></div></div>
        </div>
        ${next ? `<div class="goal-next">
          <div>
            <span class="goal-next__label">Следующий шаг</span>
            <div class="goal-next__title">${escapeHtml(next.title)}</div>
          </div>
          <button class="btn btn--ghost btn--sm" type="button" data-complete-task="${next.id}">Готово</button>
        </div>` : `<p class="goal-done">${total ? 'Все шаги выполнены — можно ставить следующую цель.' : 'Добавьте первый шаг, чтобы начать.'}</p>`}
        ${steps.length ? `<div class="goal-steps">${steps.map((task) => taskItemHtml(task, { showGoal: false })).join('')}</div>` : ''}
        <div class="goal-card__actions">
          <button class="btn btn--ghost btn--sm" type="button" data-add-step="${goal.id}">+ Шаг к цели</button>
        </div>
      </article>`;
    }).join('');

    const free = tasks.filter((task) => !task.goal_id);
    const freeHtml = free.length ? `<div class="goal-free">
      <div class="goal-free__head">
        <h4>Шаги без цели</h4>
        <span>${free.filter((task) => task.status !== 'completed').length} в плане</span>
      </div>
      <p class="goal-free__hint">Это тоже задачи: они попадают в «Мою неделю». Привяжите их к цели, если хотите видеть прогресс.</p>
      <div class="goal-free__list">${free.map((task) => taskItemHtml(task)).join('')}</div>
    </div>` : '';

    box.innerHTML = cards + freeHtml;
  }

  function fillGoalSelect() {
    const sel = $('#taskGoal');
    if (!sel) return;
    const prev = sel.value;
    sel.innerHTML = '<option value="">Без цели (свободный шаг)</option>' + (state.goals || []).map((g) =>
      `<option value="${g.id}">${escapeHtml(g.title)}</option>`
    ).join('');
    if (prev) sel.value = prev;
  }

  function taskItemHtml(t, opts = {}) {
    const done = t.status === 'completed';
    const xp = (t.difficulty || 1) * 10;
    const due = t.due_date ? fmtDateShort(t.due_date) : null;
    const goal = t.goal_id ? (state.goals || []).find((g) => Number(g.id) === Number(t.goal_id)) : null;
    return `<div class="task-item">
      <button class="task-item__check ${done ? 'is-done' : ''}" data-complete-task="${t.id}" aria-label="${done ? 'Выполнено' : 'Отметить выполненным'}" ${done ? 'disabled' : ''}>
        ${done ? '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2"><path d="m5 12 4 4 10-10"/></svg>' : ''}
      </button>
      <div class="task-item__body">
        <div class="task-item__title ${done ? 'is-done' : ''}">${escapeHtml(t.title)}</div>
        <div class="task-item__meta">
          ${opts.showGoal !== false && goal ? `<span class="task-item__goal">→ ${escapeHtml(goal.title)}</span>` : ''}
          ${due ? `<span>${escapeHtml(due)}</span>` : ''}
          ${t.planned_minutes ? `<span>${t.planned_minutes} мин</span>` : ''}
        </div>
      </div>
      <span class="task-item__xp">+${xp} XP</span>
    </div>`;
  }

  function renderTasks() {
    const box = $('#tasksList');
    if (!box) return;
    if (!state.userId) {
      box.innerHTML = '<div class="empty-hint">Войдите в профиль, чтобы добавлять задачи.</div>';
      return;
    }
    const all = state.tasks || [];
    let list = all;
    if (state.taskFilter !== 'all') list = list.filter((t) => t.status === state.taskFilter);
    list = [...list].sort((a, b) => {
      const ad = a.status === 'completed' ? 1 : 0;
      const bd = b.status === 'completed' ? 1 : 0;
      if (ad !== bd) return ad - bd;
      return String(a.due_date || '9999').localeCompare(String(b.due_date || '9999'));
    });
    if (!list.length) {
      box.innerHTML = all.length
        ? '<div class="empty-hint">В этом фильтре задач нет.</div>'
        : '<div class="empty-hint">Пока нет задач. Добавьте шаг — например, «разобрать одну тему» на 30 минут.</div>';
      return;
    }
    box.innerHTML = list.map(taskItemHtml).join('');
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

    const areas = $$('#goalAreas .filter-chip.is-active').map((btn) => btn.dataset.goalArea);
    const why = $('#goalDesc').value.trim();
    const result = $('#goalResult').value.trim();
    const description = [
      areas.length ? `Сферы: ${areas.join(', ')}` : '',
      why ? `Почему важно: ${why}` : '',
      result ? `Измеримый результат: ${result}` : '',
    ].filter(Boolean).join('\n');

    try {
      const goal = await api(`/api/users/${state.userId}/goals`, {
        method: 'POST',
        body: {
          title,
          description,
          target_date: $('#goalDate').value || null,
          priority: Number($('#goalPriority').value || 2),
        },
      });

      let stepAdded = false;
      try {
        const firstStep = $('#goalFirstStep').value.trim();
        await api(`/api/users/${state.userId}/tasks`, {
          method: 'POST',
          body: {
            title: firstStep || `Первый шаг: ${title}`,
            description: 'Маленькое действие на 30 минут, чтобы начать',
            goal_id: goal?.id || null,
            planned_minutes: 30,
            priority: 3,
            difficulty: 1,
          },
        });
        stepAdded = true;
      } catch {
        stepAdded = false;
      }

      $('#goalForm').reset();
      $$('#goalAreas .filter-chip').forEach((btn) => btn.classList.remove('is-active'));
      $('#goalForm').classList.add('is-hidden');
      await Promise.allSettled([loadGoals(), loadTasks(), loadProgress()]);
      buildWeek({ silent: true, render: false });
      renderPersonalViews();
      setProfileTab('goals');
      toast(stepAdded ? 'Цель добавлена, первый шаг — в плане недели' : 'Цель добавлена', 'success');
    } catch (err) {
      if (!(err instanceof OfflineError)) toast(err.message, 'error');
    }
  }

  async function deleteGoal(id) {
    const goal = (state.goals || []).find((item) => Number(item.id) === Number(id));
    const ok = await confirmDialog(
      'Удалить цель?',
      `«${goal?.title || 'Цель'}» исчезнет, а её шаги останутся задачами без цели.`
    );
    if (!ok) return;
    try {
      await api(`/api/goals/${id}`, { method: 'DELETE' });
      await Promise.allSettled([loadGoals(), loadTasks(), loadProgress()]);
      buildWeek({ silent: true, render: false });
      renderPersonalViews();
      toast('Цель удалена, шаги остались в задачах');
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
    const goal = goalVal ? (state.goals || []).find((item) => Number(item.id) === Number(goalVal)) : null;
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
      buildWeek({ silent: true, render: false });
      renderPersonalViews();
      toast(goal ? `Шаг добавлен к цели «${goal.title}»` : 'Задача добавлена', 'success');
    } catch (err) {
      if (!(err instanceof OfflineError)) toast(err.message, 'error');
    }
  }

  async function createWeekStep(e) {
    e?.preventDefault();
    if (!state.userId) { openUserModal(); return; }
    const title = $('#weekQuickTitle').value.trim();
    if (!title) return;
    try {
      await api(`/api/users/${state.userId}/tasks`, {
        method: 'POST',
        body: {
          title,
          description: '',
          goal_id: null,
          planned_minutes: Number($('#weekQuickMinutes').value || 30),
          priority: 2,
          difficulty: 1,
        },
      });
      $('#weekQuickTitle').value = '';
      $('#weekQuickMinutes').value = 30;
      await loadTasks();
      buildWeek({ silent: true, render: false });
      renderPersonalViews();
      toast('Шаг добавлен в неделю', 'success');
    } catch (err) {
      if (!(err instanceof OfflineError)) toast(err.message, 'error');
    }
  }

  async function completeTask(id) {
    if (!state.userId) return;
    try {
      const res = await api(`/api/tasks/${id}/complete`, { method: 'POST' });
      await Promise.allSettled([loadTasks(), loadProgress()]);
      renderDashboard();
      renderGoals();
      renderWeek();
      if (res?.xp_earned) toast(`+${res.xp_earned} XP за задачу`, 'success');
      if (res?.new_achievements?.length) toast(`Достижение: ${res.new_achievements.join(', ')}`, 'success', 4200);
    } catch (err) {
      if (!(err instanceof OfflineError)) toast(err.message, 'error');
    }
  }

  function addBusyBlock(e) {
    e?.preventDefault();
    if (!state.userId) { openUserModal(); return; }
    const title = $('#busyTitle').value.trim();
    if (!title) return;
    const start = $('#busyStart').value;
    const end = $('#busyEnd').value;
    if (!start || !end || end <= start) {
      toast('Время окончания должно быть позже начала', 'warn');
      return;
    }
    const settings = getPlanSettings();
    settings.blocks.push({
      id: `${Date.now()}-${Math.random().toString(16).slice(2, 8)}`,
      day: Number($('#busyDay').value) || 0,
      start,
      end,
      title,
    });
    savePlanSettings(settings);
    $('#busyTitle').value = '';
    if ((state.tasks || []).some((task) => task.status !== 'completed')) {
      buildWeek({ silent: true, render: false });
    }
    renderWeek();
    toast('Блок «вне учёбы» добавлен в расписание дня', 'success');
  }

  function deleteBusyBlock(id) {
    if (!state.userId) return;
    const settings = getPlanSettings();
    settings.blocks = settings.blocks.filter((block) => String(block.id) !== String(id));
    savePlanSettings(settings);
    if ((state.tasks || []).some((task) => task.status !== 'completed')) {
      buildWeek({ silent: true, render: false });
    }
    renderWeek();
    toast('Блок удалён');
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
      buildWeek({ silent: true, render: false });
      renderWeek();
      toast('Занятие добавлено', 'success');
    } catch (err) {
      if (!(err instanceof OfflineError)) toast(err.message, 'error');
    }
  }

  async function deleteScheduleItem(id) {
    try {
      await api(`/api/users/${state.userId}/schedule/${id}`, { method: 'DELETE' });
      await loadSchedule();
      buildWeek({ silent: true, render: false });
      renderWeek();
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
      buildWeek({ silent: true, render: false });
      renderWeek();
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
        setRoute(routeBtn.dataset.route, {
          studyTab: routeBtn.dataset.studyTab,
          profileTab: routeBtn.dataset.profileTab,
        });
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
      const modeBtn = e.target.closest('[data-chat-mode]');
      if (modeBtn) {
        setChatMode(modeBtn.dataset.chatMode);
        $('#chatInput')?.focus();
      }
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
    $('#quizResult').addEventListener('click', (e) => {
      const toggle = e.target.closest('[data-quiz-answer]');
      if (toggle) {
        const box = document.querySelector(`[data-quiz-answer-box="${toggle.dataset.quizAnswer}"]`);
        if (box) {
          const hidden = box.classList.toggle('is-hidden');
          toggle.textContent = hidden ? 'Показать ответ' : 'Скрыть ответ';
          toggle.setAttribute('aria-expanded', String(!hidden));
        }
      }
      const showAll = e.target.closest('#quizShowAll');
      if (showAll) {
        const boxes = $$('[data-quiz-answer-box]');
        const anyHidden = boxes.some((b) => b.classList.contains('is-hidden'));
        boxes.forEach((b) => b.classList.toggle('is-hidden', !anyHidden));
        $$('[data-quiz-answer]').forEach((btn) => {
          btn.textContent = anyHidden ? 'Скрыть ответ' : 'Показать ответ';
          btn.setAttribute('aria-expanded', String(anyHidden));
        });
        showAll.textContent = anyHidden ? 'Скрыть все ответы' : 'Показать все ответы';
      }
      if (e.target.closest('#quizShowAnswers')) $('#quizAnswers')?.classList.toggle('is-hidden');
      if (e.target.closest('#quizSaveResult')) saveQuizResult();
    });

    // study: week plan + skills
    // Optional chaining: старый закэшированный index.html не должен ломать весь app.js.
    $('#weekQuickForm')?.addEventListener('submit', createWeekStep);
    $('#buildWeekBtn')?.addEventListener('click', () => {
      if (!state.userId) return openUserModal();
      buildWeek();
    });
    $('#refreshWeekBtn')?.addEventListener('click', async () => {
      await refreshPersonal();
      buildWeek({ silent: true, render: false });
      renderPersonalViews();
      toast('Данные обновлены');
    });
    $('#planHours')?.addEventListener('change', () => {
      const settings = getPlanSettings();
      settings.hours = Number($('#planHours').value) || 2;
      savePlanSettings(settings);
      if ((state.tasks || []).some((t) => t.status !== 'completed')) buildWeek({ silent: true, render: false });
      renderWeek();
    });
    $('#busyForm')?.addEventListener('submit', addBusyBlock);
    $('#planRestDays')?.addEventListener('click', (e) => {
      const chip = e.target.closest('[data-plan-rest]');
      if (!chip) return;
      chip.classList.toggle('is-active');
      const settings = getPlanSettings();
      settings.rest = $$('#planRestDays .filter-chip.is-active').map((btn) => Number(btn.dataset.planRest));
      savePlanSettings(settings);
      if ((state.tasks || []).some((t) => t.status !== 'completed')) buildWeek({ silent: true, render: false });
      renderWeek();
    });
    $('#skillsGrid')?.addEventListener('change', (e) => {
      const input = e.target.closest('[data-skill-id]');
      if (input) toggleSkill(input.dataset.skillId, input.checked);
    });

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
    $('#goalCancelBtn').addEventListener('click', () => {
      $('#goalForm').classList.add('is-hidden');
      $('#goalForm').reset();
      $$('#goalAreas .filter-chip').forEach((btn) => btn.classList.remove('is-active'));
    });
    $('#goalForm').addEventListener('submit', createGoal);
    document.addEventListener('click', (e) => {
      const goalArea = e.target.closest('[data-goal-area]');
      if (goalArea) goalArea.classList.toggle('is-active');
      const del = e.target.closest('[data-del-goal]');
      if (del) deleteGoal(Number(del.dataset.delGoal));
      const addStep = e.target.closest('[data-add-step]');
      if (addStep) {
        setProfileTab('tasks');
        $('#taskForm')?.classList.remove('is-hidden');
        const goalSelect = $('#taskGoal');
        if (goalSelect) goalSelect.value = addStep.dataset.addStep;
        const titleInput = $('#taskTitle');
        if (titleInput) {
          titleInput.placeholder = 'Шаг к цели: что сделаете?';
          titleInput.focus();
        }
        toast('Опишите шаг — он привяжется к цели', 'info');
      }
      if (e.target.closest('#goalEmptyBtn')) {
        $('#goalForm')?.classList.remove('is-hidden');
        $('#goalTitle')?.focus();
      }
      const focusProfile = e.target.closest('[data-focus-profile]');
      if (focusProfile) openUserModal();
      const challengeBtn = e.target.closest('[data-challenge-btn]');
      if (challengeBtn && !challengeBtn.disabled) {
        if (!state.userId) { openUserModal(); return; }
        saveStore('challenge_done', localDate());
        toast('Челлендж дня отмечен', 'success');
        renderDashboard();
      }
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
    $('#addScheduleBtn')?.addEventListener('click', () => {
      if (!state.userId) return openUserModal();
      $('#scheduleForm')?.classList.toggle('is-hidden');
    });
    $('#scheduleCancelBtn')?.addEventListener('click', () => { $('#scheduleForm')?.classList.add('is-hidden'); $('#scheduleForm')?.reset(); });
    $('#scheduleForm')?.addEventListener('submit', createSchedule);
    $('#icsInput')?.addEventListener('change', (e) => { importIcs(e.target.files?.[0]); e.target.value = ''; });
    document.addEventListener('click', (e) => {
      const del = e.target.closest('[data-del-schedule]');
      if (del) deleteScheduleItem(Number(del.dataset.delSchedule));
      const delBusy = e.target.closest('[data-del-busy]');
      if (delBusy) deleteBusyBlock(delBusy.dataset.delBusy);
    });
  }

  // -------------------- Init --------------------
  async function init() {
    bindEvents();
    renderGoalAreas();
    setChatMode('answer');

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
      updateStreak();
      if (state.user) {
        rememberUser(state.user);
        await Promise.allSettled([loadGoals(), loadTasks(), loadSchedule(), loadProgress()]);
      }
    }
    renderUser();
    renderProgress();
    renderStats();
    renderPersonalViews();

    if (state.route === 'profile') refreshPersonal();
    if (state.route === 'knowledge') refreshKnowledge();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
