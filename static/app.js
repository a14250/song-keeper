/* ============ 状态 ============ */
const state = {
  tracks: [],
  groups: [],
  stats: {},
  selected: {},
  filter: 'all',
  query: '',
  sort: 'title',
  current: null,
  tasks: [],
  collapsed: new Set(),
  pollTimer: null,
};

const FIXABLE_ISSUES = new Set([
  'wrapped_list', 'literal_escape', 'placeholder',
  'no_lyric', 'plain_text', 'blank_heavy', 'read_error',
]);

const ISSUE_META = {
  wrapped_list:    { cls: 'warn', label: '列表包裹需拆解' },
  literal_escape:  { cls: 'warn', label: '换行写成字面 \n' },
  placeholder:     { cls: 'bad',  label: '歌词空占位' },
  no_lyric:        { cls: 'bad',  label: '未内嵌歌词' },
  instrumental:    { cls: 'cover',label: '纯音乐' },
  plain_text:      { cls: 'neutral', label: '纯文本歌词' },
  blank_heavy:     { cls: 'warn', label: '空行重复' },
  read_error:      { cls: 'bad',  label: '读取失败' },
};

const LYRIC_FORMAT_META = {
  lrc:           { cls: 'cover',   label: 'LRC 时间轴' },
  plain:         { cls: 'neutral', label: '纯文本' },
  empty:         { cls: 'bad',     label: '无歌词' },
  instrumental:  { cls: 'cover',   label: '纯音乐' },
};

const FILTERS = [
  { key: 'all',         label: '全部' },
  { key: 'problem',     label: '问题歌曲' },
  { key: 'duplicate',   label: '重复' },
  { key: 'no_lyric',    label: '缺歌词' },
  { key: 'no_timestamp',label: '无时间轴' },
  { key: 'no_cover',    label: '缺封面' },
  { key: 'instrumental', label: '纯音乐' },
];

const $ = (id) => document.getElementById(id);

function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>'\u0022]/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));
}

function toast(msg, duration = 2200) {
  const t = $('toast');
  t.textContent = msg;
  t.classList.remove('hidden');
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.add('hidden'), duration);
}

function lockBody(lock) {
  document.body.classList.toggle('modal-open', lock);
  document.documentElement.classList.toggle('modal-open', lock);
}

/* ============ 扫描 ============ */
async function scanFolder() {
  const folder = $('folder-input').value.trim();
  if (!folder) { toast('请先选择歌曲文件夹'); return; }
  $('btn-scan').disabled = true;
  try {
    const resp = await fetch('/api/scan', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ folder, recursive: true }),
    });
    const data = await resp.json();
    state.tracks = data.tracks || [];
    state.groups = data.groups || [];
    state.stats = data.stats || {};
    state.selected = {};
    render();
    pushHistory(folder);
    if (!state.tracks.length) toast('该文件夹内未找到可识别的音频');
  } catch (e) {
    toast('扫描失败：' + e.message);
  } finally {
    $('btn-scan').disabled = false;
  }
}

function pickFolder() {
  if (window.SkBridge && typeof window.SkBridge.pickFolder === 'function') {
    window.SkBridge.pickFolder();
    return;
  }
  pickFolderFromServer();
}

async function pickFolderFromServer() {
  try {
    const resp = await fetch('/api/pick-folder', { method: 'POST' });
    const data = await resp.json();
    if (data.folder) { $('folder-input').value = data.folder; scanFolder(); }
    else if (data.error) toast('目录选择器不可用：' + data.error);
  } catch (e) { toast('打开目录选择失败：' + e.message); }
}

window.skFolderPicked = function (path) {
  if (!path) return;
  $('folder-input').value = path;
  pushHistory(path);
  scanFolder();
};
window.skFolderPickError = function (msg) { toast(msg || '目录选择失败'); };
window.skFolderPickCancel = function () { };

function storageAccessGranted() {
  if (window.SkBridge && typeof window.SkBridge.hasAllFilesAccess === 'function') {
    try { return window.SkBridge.hasAllFilesAccess(); } catch (e) { return true; }
  }
  return true;
}
function warnIfNoStorage() {
  if (!storageAccessGranted()) {
    toast('未授予所有文件访问，修复/删除可能失败，请在系统设置中开启');
    return false;
  }
  return true;
}

/* ============ 目录历史 ============ */
const HISTORY_KEY = 'sk_folder_history';
const HISTORY_MAX = 20;

function getHistory() {
  try {
    const raw = JSON.parse(localStorage.getItem(HISTORY_KEY) || '[]');
    return Array.isArray(raw) ? raw.filter(x => typeof x === 'string' && x.trim()) : [];
  } catch { return []; }
}
function setHistory(list) {
  localStorage.setItem(HISTORY_KEY, JSON.stringify(list.slice(0, HISTORY_MAX)));
}
function pushHistory(folder) {
  const f = (folder || '').trim();
  if (!f) return;
  setHistory([f, ...getHistory().filter(x => x !== f)]);
}
function renderHistory() {
  const box = $('folder-history');
  const list = getHistory();
  const cur = $('folder-input').value.trim();
  if (!list.length) { box.classList.add('hidden'); return; }
  let html = '<div class="history-head"><span>最近目录</span>' +
    '<button id="history-clear" class="history-clear" type="button">清除历史</button></div>';
  for (const p of list) {
    const active = p === cur ? ' active' : '';
    html += `<div class="history-item${active}" data-path="${escapeHtml(p)}">
      <span class="history-path" title="${escapeHtml(p)}">${escapeHtml(p)}</span>
      <button class="history-del" data-path="${escapeHtml(p)}" title="移除该目录" type="button">×</button>
    </div>`;
  }
  box.innerHTML = html;
  box.classList.remove('hidden');
}
function hideHistory() { $('folder-history').classList.add('hidden'); }

function bindHistory() {
  const input = $('folder-input');
  const wrap = document.querySelector('.folder-wrap');
  input.addEventListener('focus', renderHistory);
  input.addEventListener('click', renderHistory);
  document.addEventListener('mousedown', (e) => {
    if (wrap && !wrap.contains(e.target)) hideHistory();
  });
  $('folder-history').addEventListener('click', (e) => {
    const clearBtn = e.target.closest('#history-clear');
    if (clearBtn) {
      setHistory([]);
      renderHistory();
      return;
    }
    const del = e.target.closest('.history-del');
    const item = e.target.closest('.history-item');
    if (del && item) {
      const p = item.dataset.path;
      setHistory(getHistory().filter(x => x !== p));
      if (input.value.trim() === p) input.value = '';
      renderHistory();
      return;
    }
    if (item) {
      input.value = item.dataset.path;
      hideHistory();
      scanFolder();
    }
  });
  const h = getHistory();
  if (h.length && !input.value.trim()) input.value = h[0];
}

/* ============ 过滤 / 排序 ============ */
function isProblem(t) {
  return (t.issues || []).some(i => FIXABLE_ISSUES.has(i));
}

function matchQuery(t) {
  const q = state.query.trim().toLowerCase();
  if (!q) return true;
  return [t.title, t.artist, t.album, t.filename].some(v =>
    String(v || '').toLowerCase().includes(q));
}

function matchFilter(t) {
  switch (state.filter) {
    case 'problem': return isProblem(t);
    case 'duplicate': return (t.group_size || 1) > 1;
    case 'no_lyric': return !t.has_lyric;
    case 'no_timestamp': return t.has_lyric && !t.has_timestamp;
    case 'no_cover': return !t.has_cover;
    case 'instrumental': return (t.issues || []).includes('instrumental');
    default: return true;
  }
}

function issueCount(t) {
  return (t.issues || []).filter(i => FIXABLE_ISSUES.has(i)).length;
}

function sorted(list) {
  const arr = [...list];
  const cmp = {
    title:    (a, b) => String(a.title || '').localeCompare(String(b.title || ''), 'zh-Hans-CN'),
    artist:   (a, b) => String(a.artist || '').localeCompare(String(b.artist || ''), 'zh-Hans-CN'),
    bitrate:  (a, b) => (b.bitrate || 0) - (a.bitrate || 0),
    duration: (a, b) => (b.duration || 0) - (a.duration || 0),
    size:     (a, b) => (b.size || 0) - (a.size || 0),
    issues:   (a, b) => issueCount(b) - issueCount(a),
  };
  arr.sort(cmp[state.sort] || cmp.title);
  return arr;
}

function getVisible() {
  return sorted(state.tracks.filter(t => matchQuery(t) && matchFilter(t)));
}

/* ============ 渲染 ============ */
function render() {
  renderStats();
  renderFilters();
  renderList();
  renderSelected();
}

function renderStats() {
  const s = state.stats;
  const cards = [
    { num: s.total || 0, label: '扫描曲目', cls: '' },
    { num: s.duplicates || 0, label: '重复组', cls: 'c-orange' },
    { num: s.no_lyric || 0, label: '缺歌词', cls: 'c-red' },
    { num: s.no_timestamp || 0, label: '无时间轴', cls: 'c-orange' },
    { num: s.no_cover || 0, label: '缺封面', cls: 'c-blue' },
    { num: s.need_fix || 0, label: '需修复', cls: 'c-green' },
  ];
  $('stats').innerHTML = cards.map(c => `
    <div class="stat-card">
      <div class="stat-num ${c.cls}">${c.num}</div>
      <div class="stat-label">${c.label}</div>
    </div>`).join('');
}

function renderFilters() {
  $('filters').innerHTML = FILTERS.map(f => `
    <button class="filter-chip ${state.filter === f.key ? 'active' : ''}" data-filter="${f.key}">${f.label}</button>
  `).join('');
}

function fmtQuality(t) {
  const parts = [];
  if (t.format) parts.push(t.format.toUpperCase());
  if (t.bitrate) parts.push(t.bitrate + ' kbps');
  if (t.sample_rate) parts.push((t.sample_rate / 1000).toFixed(1) + ' kHz');
  if (t.lossless) parts.push('无损');
  return parts.join(' · ');
}

function fmtDuration(sec) {
  if (!sec) return '--:--';
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return `${m}:${String(s).padStart(2, '0')}`;
}

function fmtSize(bytes) {
  if (!bytes) return '';
  if (bytes < 1024) return bytes + ' B';
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
  return (bytes / 1024 / 1024).toFixed(1) + ' MB';
}

function issueChips(t) {
  return (t.issues || []).map(i => {
    const m = ISSUE_META[i] || { cls: 'neutral', label: i };
    return `<span class="chip ${m.cls}">${escapeHtml(m.label)}</span>`;
  }).join('');
}

function lyricFormatChip(t) {
  const m = LYRIC_FORMAT_META[t.lyric_format] || LYRIC_FORMAT_META.empty;
  let extra = '';
  if (t.lyric_format === 'lrc') extra = `<span class="chip neutral">${t.time_lines || 0} 行</span>`;
  else if (t.lyric_format === 'plain') extra = `<span class="chip neutral">${t.line_count || 0} 行</span>`;
  return `<span class="chip ${m.cls}">${escapeHtml(m.label)}</span>${extra}`;
}

function groupVisible(list) {
  const map = new Map();
  list.forEach(t => {
    const gid = t.group_id == null ? `u-${t.path}` : t.group_id;
    if (!map.has(gid)) map.set(gid, []);
    map.get(gid).push(t);
  });
  return [...map.values()].map(members => {
    members.sort((a, b) => Number(b.is_best) - Number(a.is_best));
    return members;
  });
}

function renderList() {
  const visible = getVisible();
  const groups = groupVisible(visible);
  $('all-count').textContent = visible.length;
  $('all-sub').textContent = state.query ? `搜索「${state.query}」的结果` : `全部曲目 · ${groups.length} 组`;
  $('track-list').innerHTML = groups.map(groupHtml).join('');
  $('empty').classList.toggle('hidden', state.tracks.length > 0);
  bindRowEvents();
}

function groupHtml(members) {
  const best = members[0];
  const dup = members.length > 1;
  if (!dup) return `<div class="dup-group">${members.map(rowHtml).join('')}</div>`;

  const rejects = members.filter(m => !m.is_best);
  const gid = best.group_id != null ? String(best.group_id) : best.path;
  const allChecked = rejects.length > 0 && rejects.every(r => isSelected(r.path));
  const head = `
    <div class="dup-group-head">
      <label class="group-check">
        <input type="checkbox" class="group-check-box" data-group="${escapeHtml(gid)}" ${allChecked ? 'checked' : ''} ${rejects.length ? '' : 'disabled'}>
        <span>全选本组次品</span>
      </label>
      <div class="dup-group-title">${escapeHtml(best.title)}</div>
      <div class="dup-group-meta">${escapeHtml(best.artist || '未知艺人')} · ${members.length} 个版本</div>
      <span class="group-badge">重复组</span>
    </div>`;
  return `<div class="dup-group" data-group="${escapeHtml(gid)}">${head}${members.map(rowHtml).join('')}</div>`;
}

function rowHtml(t) {
  const checked = isSelected(t.path) ? 'checked' : '';
  const isDupBest = (t.group_size || 1) > 1 && t.is_best;
  const cbDisabled = isDupBest ? 'disabled' : '';
  const tags = [];
  if (t.is_best) tags.push(`<span class="tag best">最佳版本</span>`);
  if ((t.group_size || 1) > 1 && !t.is_best) tags.push(`<span class="tag duplicate">重复</span>`);

  return `
  <div class="track-row ${t.is_best ? 'best' : ''} ${isSelected(t.path) ? 'selected' : ''}" data-path="${escapeHtml(t.path)}">
    <input type="checkbox" class="track-check" data-path="${escapeHtml(t.path)}" ${checked} ${cbDisabled}>
    <div class="track-cover">♪</div>
    <div class="track-main">
      <div class="track-title">${escapeHtml(t.title)}</div>
      <div class="track-artist">${escapeHtml(t.artist || '未知艺人')} · ${escapeHtml(t.album || '')}</div>
    </div>
    <div class="track-side">
      <div class="track-tags">${tags.join('')}</div>
      <div class="track-meta">
        <span class="meta-chip">${escapeHtml(fmtQuality(t))}</span>
        <span class="meta-chip">${fmtDuration(t.duration)}</span>
        ${t.size ? `<span class="meta-chip">${fmtSize(t.size)}</span>` : ''}
      </div>
      <div class="status-dots">
        <span class="dot ${t.has_lyric ? 'on' : 'off'}">词</span>
        <span class="dot ${t.has_cover ? 'on' : 'off'}">封面</span>
      </div>
      <div class="chips">${lyricFormatChip(t)}${issueChips(t)}</div>
    </div>
  </div>`;
}

function bindRowEvents() {
  document.querySelectorAll('.track-row').forEach(row => {
    row.addEventListener('click', () => openSheet(row.dataset.path));
    const cb = row.querySelector('.track-check');
    cb.addEventListener('click', e => {
      e.stopPropagation();
      toggleSelect(cb.dataset.path, cb.checked);
    });
  });

  document.querySelectorAll('.group-check-box').forEach(cb => {
    cb.addEventListener('change', () => {
      const gid = cb.dataset.group;
      const rejects = state.tracks.filter(t =>
        (t.group_id != null ? String(t.group_id) : t.path) === gid && !t.is_best);
      rejects.forEach(r => cb.checked ? selSet().add(r.path) : selSet().delete(r.path));
      renderList(); renderSelected();
    });
  });
}

/* ============ 选择 ============ */
function selSet() {
  const key = state.filter;
  if (!state.selected[key]) state.selected[key] = new Set();
  return state.selected[key];
}
function isSelected(path) { return selSet().has(path); }

function toggleSelect(path, on) {
  on ? selSet().add(path) : selSet().delete(path);
  renderList();
  renderSelected();
}

function renderSelected() {
  const vis = getVisible();
  const n = selSet().size;
  $('selected-count').textContent = n ? `已选 ${n} 首` : '未选择';
  const selectable = vis.filter(t => (t.group_size || 1) > 1 ? !t.is_best : true);
  $('check-all').checked = selectable.length > 0 && selectable.every(t => isSelected(t.path));
}

function toggleAll(on) {
  getVisible().forEach(t => {
    if ((t.group_size || 1) > 1 && t.is_best) { selSet().delete(t.path); return; }
    on ? selSet().add(t.path) : selSet().delete(t.path);
  });
  renderList();
  renderSelected();
}

/* ============ 批量修复 ============ */
function collectPaths() {
  return [...selSet()];
}

async function runFix(paths, options) {
  if (!paths.length) { toast('请先勾选要处理的曲目'); return false; }
  if (!warnIfNoStorage()) return false;
  try {
    const resp = await fetch('/api/fix', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ paths, options }),
    });
    const data = await resp.json();
    if (!data.started) { toast(data.error || '未启动'); return false; }
    startPoll();
    return true;
  } catch (e) {
    toast('修复请求失败：' + e.message);
    return false;
  }
}

function batchFixLyric() {
  runFix(collectPaths(), {
    fix_lyric: true,
    use_lrc: $('opt-lrc').checked,
    embed_cover: false,
    backup_fill: $('opt-backup').checked,
  });
}

function batchEmbedCover() {
  runFix(collectPaths(), {
    fix_lyric: false,
    use_lrc: false,
    embed_cover: true,
    backup_fill: $('opt-backup').checked,
  });
}

function collectTimelinePaths() {
  const base = selSet().size ? [...selSet()] : getVisible().map(t => t.path);
  const byPath = Object.fromEntries(state.tracks.map(t => [t.path, t]));
  return base.filter(p => {
    const t = byPath[p];
    return t && t.has_lyric && !t.has_timestamp;
  });
}

function batchTimeline() {
  const paths = collectTimelinePaths();
  if (!paths.length) { toast('没有需要补时间轴的曲目'); return; }
  runFix(paths, {
    fix_lyric: true,
    use_lrc: $('opt-lrc').checked,
    embed_cover: false,
    backup_fill: $('opt-backup').checked,
    timeline: true,
  });
}

/* ============ 一键修复 ============ */
let pendingAutofixPaths = [];

function planGroup(title, items) {
  if (!items || !items.length) return '';
  const rows = items.map(x => {
    const head = escapeHtml(x.title || shortName(x.path));
    const sub = x.artist ? ` · ${escapeHtml(x.artist)}` : '';
    return `<li class="confirm-item">${head}${sub}</li>`;
  }).join('');
  return `<div class="plan-group"><div class="plan-group-title">${title} · ${items.length}</div><ul class="confirm-list plan-list">${rows}</ul></div>`;
}

async function openAutofix() {
  const folder = $('folder-input').value.trim();
  if (!folder) { toast('请先选择歌曲文件夹'); return; }
  const paths = collectPaths();
  if (!paths.length) { toast('请先勾选要一键修复的曲目'); return; }
  pendingAutofixPaths = paths;
  try {
    const resp = await fetch('/api/autofix/plan', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ folder, paths }),
    });
    const plan = await resp.json();
    if (plan.error) { toast(plan.error); return; }
    const c = plan.counts || {};
    const total = (c.cover || 0) + (c.lyric || 0) + (c.dup || 0);
    $('autofix-plan').innerHTML = total
      ? planGroup('内嵌封面', plan.cover) + planGroup('修复歌词', plan.lyric) + planGroup('去重清理', plan.dup)
      : '<p class="confirm-desc">所选曲目没有需要修复或去重的问题。</p>';
    $('autofix-mask').classList.remove('hidden');
    $('autofix-dialog').classList.remove('hidden');
    lockBody(true);
  } catch (e) { toast('获取修复计划失败：' + e.message); }
}

function closeAutofix() {
  $('autofix-mask').classList.add('hidden');
  $('autofix-dialog').classList.add('hidden');
  lockBody(false);
}

async function confirmAutofix() {
  const folder = $('folder-input').value.trim();
  const paths = pendingAutofixPaths;
  const options = {
    fix_lyric: true, embed_cover: true,
    use_lrc: $('opt-lrc').checked, backup_fill: $('opt-backup').checked,
  };
  closeAutofix();
  if (!folder || !paths.length) { toast('请先勾选要一键修复的曲目'); return; }
  if (!warnIfNoStorage()) return;
  try {
    const resp = await fetch('/api/autofix', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ folder, paths, options }),
    });
    const data = await resp.json();
    if (!data.started) { toast(data.error || '未启动'); return; }
    startPoll();
  } catch (e) { toast('一键修复启动失败：' + e.message); }
}

/* ============ 批量删除 / 去重 ============ */
let pendingDelete = { paths: [], mode: 'delete' };

function openDeleteConfirm(paths, mode = 'delete') {
  pendingDelete = { paths: [...paths], mode };
  if (!pendingDelete.paths.length) {
    toast(mode === 'dedup' ? '没有可清理的重复冗余副本' : '请先勾选要删除的曲目');
    return;
  }
  const n = pendingDelete.paths.length;
  if (mode === 'dedup') {
    $('confirm-title').textContent = `确认去重清理 ${n} 个冗余副本？`;
    $('confirm-desc').textContent = '每组将保留最佳版本，其余冗余副本将被直接删除。';
  } else {
    $('confirm-title').textContent = n > 1 ? `确认删除 ${n} 首歌曲？` : '确认删除这首歌曲？';
    $('confirm-desc').textContent = '删除后将从列表移除，且无法恢复。';
  }
  $('confirm-list').innerHTML = pendingDelete.paths.map(p => {
    const t = state.tracks.find(x => x.path === p);
    const name = t ? `${t.title} · ${t.artist || '未知艺人'}` : p;
    return `<li class="confirm-item">${escapeHtml(name)}</li>`;
  }).join('');
  $('confirm-mask').classList.remove('hidden');
  $('confirm-dialog').classList.remove('hidden');
  lockBody(true);
}

function closeDeleteConfirm() {
  pendingDelete = { paths: [], mode: 'delete' };
  $('confirm-mask').classList.add('hidden');
  $('confirm-dialog').classList.add('hidden');
  lockBody(false);
}

async function confirmDelete() {
  const { paths, mode } = pendingDelete;
  closeDeleteConfirm();
  if (!paths.length) return;
  if (!warnIfNoStorage()) return;
  try {
    const url = mode === 'dedup' ? '/api/dedup' : '/api/delete';
    const resp = await fetch(url, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ folder: $('folder-input').value.trim(), paths }),
    });
    const data = await resp.json();
    if (!data.started) { toast(data.error || '未启动'); return; }
    startPoll();
  } catch (e) {
    toast('请求失败：' + e.message);
  }
}

function batchDelete() { openDeleteConfirm(collectPaths(), 'delete'); }

function batchDedup() {
  const dup = getVisible().filter(t => (t.group_size || 1) > 1 && !t.is_best);
  openDeleteConfirm(dup.map(t => t.path), 'dedup');
}

function sheetDelete() { if (state.current) openDeleteConfirm([state.current], 'delete'); }

async function diagOnline() {
  try {
    const resp = await fetch('/api/diag/online', { method: 'POST' });
    const data = await resp.json();
    const info = data.info || {};
    const lines = [`网络自检（Python ${info.python || '?'}）`];
    lines.push(`证书：${info.ca_exists ? '已就绪' : '缺失/不可读'}`);
    (info.probes || []).forEach(p => {
      lines.push(`${p.source}：${p.ok ? p.detail : '✕ ' + p.detail}`);
    });
    const f = info.fetch || {};
    if (f.error) {
      lines.push(`实测抓取：✕ ${f.error}`);
    } else {
      lines.push(`实测抓取：歌词 ${f.lyric_len || 0} 字 · 封面 ${f.cover_bytes || 0}B（${f.source || '—'}${f.cover_mime ? ' · ' + f.cover_mime : ''}）`);
      if (f.search_fail) lines.push(`检索异常：${f.search_fail}`);
      if (f.cover_fail) lines.push(`封面异常：${f.cover_fail}`);
      if (f.cover_url) lines.push(`封面地址：${f.cover_url}`);
    }
    toast(lines.join('\n'), 6000);
  } catch (e) {
    toast('自检请求失败：' + e.message);
  }
}

/* ============ 多任务面板 ============ */
function startPoll() {
  if (state.pollTimer) clearTimeout(state.pollTimer);
  const tick = async () => {
    const resp = await fetch('/api/progress');
    const data = await resp.json();
    state.tasks = data.tasks || [];
    renderTasks();
    const active = state.tasks.some(t => t.status === 'running' || t.status === 'paused');
    if (active) {
      state.pollTimer = setTimeout(tick, 600);
    } else {
      state.pollTimer = null;
      rescanSilently();
    }
  };
  tick();
}

async function rescanSilently() {
  const folder = $('folder-input').value.trim();
  if (!folder) return;
  try {
    const resp = await fetch('/api/scan', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ folder, recursive: true }),
    });
    const d = await resp.json();
    state.tracks = d.tracks || [];
    state.groups = d.groups || [];
    state.stats = d.stats || {};
    render();
  } catch (e) { }
}

function taskSummary(results) {
  const ACTIONS_OK = new Set(['lyric_fixed', 'lrc', 'cover_from_file', 'lyric_backup', 'cover_backup', 'deleted']);
  const FAIL_ACTS = ['failed', 'backup_failed', 'missing', 'cover_failed', 'cover_unsupported', 'lyric_missing'];
  let ok = 0, backup = 0, fail = 0;
  (results || []).forEach(r => {
    const acts = r.actions || [];
    if (acts.some(a => FAIL_ACTS.includes(a))) { fail++; return; }
    if (acts.includes('lyric_backup') || acts.includes('cover_backup')) backup++;
    if (acts.some(a => ACTIONS_OK.has(a))) ok++;
  });
  return { ok, backup, fail };
}

function statusLabel(t) {
  switch (t.status) {
    case 'running': return '进行中';
    case 'paused': return '已暂停';
    case 'interrupted': return '已中断 · 可继续';
    case 'stopped': return '已终止';
    default: return '已完成';
  }
}

function renderTasks() {
  const panel = $('task-panel');
  if (!state.tasks.length) { panel.classList.add('hidden'); panel.innerHTML = ''; return; }
  panel.classList.remove('hidden');

  const finished = state.tasks.filter(t => t.status === 'done' || t.status === 'stopped');
  const bar = finished.length
    ? `<div class="task-panel-bar">
         <span class="task-panel-title">任务记录</span>
         <button id="btn-clear-done" class="mini-btn">清空已完成 (${finished.length})</button>
       </div>`
    : '';
  panel.innerHTML = bar + state.tasks.map(taskCardHtml).join('');

  panel.querySelectorAll('.task-actions button').forEach(btn => {
    btn.addEventListener('click', e => {
      e.stopPropagation();
      const tid = btn.dataset.tid;
      if (!tid) { toast('任务标识缺失，请刷新后重试'); return; }
      controlTask(tid, btn.dataset.act);
    });
  });
  panel.querySelectorAll('.task-head[data-toggle]').forEach(head => {
    head.addEventListener('click', () => {
      const tid = head.dataset.toggle;
      state.collapsed.has(tid) ? state.collapsed.delete(tid) : state.collapsed.add(tid);
      renderTasks();
    });
  });
  panel.querySelectorAll('[data-del]').forEach(btn => {
    btn.addEventListener('click', e => {
      e.stopPropagation();
      deleteTask(btn.dataset.del);
    });
  });
  const clearBtn = $('btn-clear-done');
  if (clearBtn) clearBtn.addEventListener('click', clearDoneTasks);
}

function taskCardHtml(t) {
  const pct = t.total ? Math.round((t.done / t.total) * 100) : 0;
  const sum = taskSummary(t.results);
  const running = t.status === 'running';
  const paused = t.status === 'paused';
  const interrupted = t.status === 'interrupted';
  const finished = t.status === 'done' || t.status === 'stopped';
  const collapsed = finished && state.collapsed.has(t.id);
  const stage = t.stage ? `<span class="task-stage">${escapeHtml(t.stage)}</span>` : '';

  const chips = `
    <div class="task-summary">
      ${sum.ok ? `<span class="summary-chip ok">成功 ${sum.ok}</span>` : ''}
      ${sum.backup ? `<span class="summary-chip backup">在线补全 ${sum.backup}</span>` : ''}
      ${sum.fail ? `<span class="summary-chip fail">失败 ${sum.fail}</span>` : ''}
    </div>`;

  const FAIL_ACTS = ['failed', 'backup_failed', 'missing', 'cover_failed', 'cover_unsupported', 'lyric_missing'];
  const fails = (t.results || []).filter(r => (r.actions || []).some(a => FAIL_ACTS.includes(a)));
  const failHtml = fails.length ? `
    <div class="task-fails">
      ${fails.slice(0, 5).map(r => {
        const msg = (r.error || r.cover_fail || '').split('\n')[0] || (r.actions || []).join('、');
        return `<div class="task-fail-item"><span class="task-fail-name">${escapeHtml(shortName(r.path))}</span><span class="task-fail-msg">${escapeHtml(msg)}</span></div>`;
      }).join('')}
      ${fails.length > 5 ? `<div class="task-fail-more">…共 ${fails.length} 首失败</div>` : ''}
    </div>` : '';

  let actions = '';
  if (running) actions = `<button class="mini-btn" data-tid="${escapeHtml(t.id)}" data-act="pause">暂停</button><button class="mini-btn danger" data-tid="${escapeHtml(t.id)}" data-act="stop">终止</button>`;
  else if (paused) actions = `<button class="mini-btn" data-tid="${escapeHtml(t.id)}" data-act="resume">继续</button><button class="mini-btn danger" data-tid="${escapeHtml(t.id)}" data-act="stop">终止</button>`;
  else if (interrupted) actions = `<button class="mini-btn" data-tid="${escapeHtml(t.id)}" data-act="resume">继续</button><button class="mini-btn danger" data-tid="${escapeHtml(t.id)}" data-act="stop">终止</button>`;

  const delBtn = (finished || interrupted)
    ? `<button class="mini-btn danger" data-del="${escapeHtml(t.id)}" aria-label="删除记录">删除</button>` : '';
  const arrow = finished ? `<span class="collapse-arrow ${collapsed ? 'closed' : ''}">▾</span>` : '';

  return `
  <div class="task-card ${t.status} ${collapsed ? 'collapsed' : ''}">
    <div class="task-head" ${finished ? `data-toggle="${escapeHtml(t.id)}"` : ''}>
      <div class="task-title">
        <span class="spinner ${running ? '' : 'hidden'}"></span>
        <span>${escapeHtml(t.name)}</span>${stage}
        <span class="task-status">${statusLabel(t)}</span>
      </div>
      <div class="task-side">
        <div class="task-count">${t.done} / ${t.total}</div>
        ${delBtn}
        ${arrow}
      </div>
    </div>
    <div class="task-body">
      ${running || paused || interrupted ? `<div class="task-current">${escapeHtml(shortName(t.current))}</div>` : ''}
      <div class="task-track"><div class="task-bar" style="width:${pct}%"></div></div>
      ${chips}
      ${failHtml}
    </div>
    <div class="task-actions">${actions}</div>
  </div>`;
}

async function controlTask(tid, act) {
  try {
    const resp = await fetch(`/api/task/${tid}/${act}`, { method: 'POST' });
    const data = await resp.json();
    if (!data.ok) { toast(data.error || '操作失败'); return; }
    const t = state.tasks.find(x => x.id === tid);
    if (act === 'pause') {
      if (t) { t.paused = true; t.status = 'paused'; }
      toast('已暂停，当前曲目处理完成后挂起');
    } else if (act === 'resume') {
      if (t) { t.paused = false; t.status = 'running'; }
      toast('已继续');
    } else if (act === 'stop') {
      toast('正在终止，当前曲目处理完成后停止');
    }
    renderTasks();
    startPoll();
  } catch (e) { toast('任务控制失败：' + e.message); }
}

async function deleteTask(tid) {
  try {
    const resp = await fetch(`/api/task/${tid}/delete`, { method: 'POST' });
    const data = await resp.json();
    if (!data.ok) { toast(data.error || '删除失败'); return; }
    state.collapsed.delete(tid);
    startPoll();
  } catch (e) { toast('删除记录失败：' + e.message); }
}

async function clearDoneTasks() {
  try {
    const resp = await fetch('/api/tasks/clear', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ all: false }),
    });
    const data = await resp.json();
    if (!data.ok) { toast('清空失败'); return; }
    state.collapsed.clear();
    startPoll();
  } catch (e) { toast('清空记录失败：' + e.message); }
}

function shortName(p) {
  return p ? p.split('/').pop().split('\\').pop() : '';
}

/* ============ 详情抽屉 ============ */
async function openSheet(path) {
  state.current = path;
  try {
    const resp = await fetch('/api/inspect', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    });
    const t = await resp.json();
    $('sheet-title').textContent = t.title || '未命名';
    $('sheet-artist').textContent = t.artist || '未知艺人';
    $('sheet-lyric').textContent = t.lyric || '暂无歌词';
    const cover = $('sheet-cover');
    cover.innerHTML = t.cover_base64 ? `<img src="${t.cover_base64}" alt="封面">` : '♪';
    $('sheet-chips').innerHTML = issueChips(t) + lyricFormatChip(t);
    renderSheetMeta(t);
    $('sheet-mask').classList.remove('hidden');
    $('sheet').classList.remove('hidden');
    lockBody(true);
  } catch (e) { toast('读取详情失败：' + e.message); }
}

function renderSheetMeta(t) {
  const fmtMeta = LYRIC_FORMAT_META[t.lyric_format] || LYRIC_FORMAT_META.empty;
  const items = [
    { label: '格式', value: (t.format || '未知').toUpperCase() },
    { label: '音质', value: fmtQuality(t) },
    { label: '时长', value: fmtDuration(t.duration) },
    { label: '大小', value: fmtSize(t.size) || '—' },
    { label: '歌词', value: fmtMeta.label + (t.time_lines ? `（${t.time_lines} 时间轴行）` : '') },
    { label: '歌词字数', value: t.line_count ? `${t.line_count} 行` : '—' },
    { label: '封面', value: t.has_cover ? (t.cover_size ? fmtSize(t.cover_size) : '已内嵌') : '无' },
  ];
  $('sheet-meta-grid').innerHTML = items.map(it => `
    <div class="meta-item">
      <div class="meta-item-label">${it.label}</div>
      <div class="meta-item-value">${escapeHtml(it.value)}</div>
    </div>`).join('');
}

function closeSheet() {
  $('sheet-mask').classList.add('hidden');
  $('sheet').classList.add('hidden');
  state.current = null;
  lockBody(false);
}

function sheetFixLyric() {
  if (!state.current) return;
  runFix([state.current], {
    fix_lyric: true, use_lrc: $('opt-lrc').checked,
    embed_cover: false, backup_fill: $('opt-backup').checked,
  }).then(ok => { if (ok) openSheet(state.current); });
}

function sheetEmbedCover() {
  if (!state.current) return;
  runFix([state.current], {
    fix_lyric: false, use_lrc: false,
    embed_cover: true, backup_fill: $('opt-backup').checked,
  }).then(ok => { if (ok) openSheet(state.current); });
}

function sheetBackup() {
  if (!state.current) return;
  runFix([state.current], {
    fix_lyric: true, use_lrc: false,
    embed_cover: true, backup_fill: true,
  }).then(ok => { if (ok) openSheet(state.current); });
}

function sheetPickCover() {
  if (!state.current) return;
  $('cover-file').click();
}

async function onCoverFileChange(e) {
  const file = e.target.files && e.target.files[0];
  e.target.value = '';
  if (!file || !state.current) return;
  const folder = $('folder-input').value.trim();
  const fd = new FormData();
  fd.append('path', state.current);
  fd.append('folder', folder);
  fd.append('file', file);
  try {
    const resp = await fetch('/api/cover/upload', { method: 'POST', body: fd });
    const data = await resp.json();
    if (data.ok) { toast('封面已嵌入'); openSheet(state.current); }
    else toast('封面写入失败：' + (data.error || '未知错误'));
  } catch (err) { toast('上传失败：' + err.message); }
}

/* ============ 事件绑定 ============ */
function bind() {
  $('btn-scan').addEventListener('click', scanFolder);
  $('folder-input').addEventListener('keydown', e => { if (e.key === 'Enter') scanFolder(); });
  $('btn-browse').addEventListener('click', pickFolder);
  bindHistory();

  $('check-all').addEventListener('change', e => toggleAll(e.target.checked));
  $('filters').addEventListener('click', e => {
    const chip = e.target.closest('.filter-chip');
    if (!chip) return;
    state.filter = chip.dataset.filter;
    renderFilters(); renderList(); renderSelected();
  });

  $('search-input').addEventListener('input', e => {
    state.query = e.target.value;
    renderList(); renderSelected();
  });
  $('sort-select').addEventListener('change', e => {
    state.sort = e.target.value;
    renderList(); renderSelected();
  });

  $('btn-fix-lyric').addEventListener('click', batchFixLyric);
  $('btn-timeline').addEventListener('click', batchTimeline);
  $('btn-embed-cover').addEventListener('click', batchEmbedCover);
  $('btn-dedup').addEventListener('click', batchDedup);
  $('btn-delete').addEventListener('click', batchDelete);
  $('btn-autofix').addEventListener('click', openAutofix);
  $('btn-diag').addEventListener('click', diagOnline);

  $('sheet-close').addEventListener('click', closeSheet);
  $('sheet-mask').addEventListener('click', closeSheet);
  $('sheet-fix-lyric').addEventListener('click', sheetFixLyric);
  $('sheet-embed-cover').addEventListener('click', sheetEmbedCover);
  $('sheet-backup').addEventListener('click', sheetBackup);
  $('sheet-pick-cover').addEventListener('click', sheetPickCover);
  $('cover-file').addEventListener('change', onCoverFileChange);
  $('sheet-delete').addEventListener('click', sheetDelete);

  $('confirm-cancel').addEventListener('click', closeDeleteConfirm);
  $('confirm-mask').addEventListener('click', closeDeleteConfirm);
  $('confirm-ok').addEventListener('click', confirmDelete);

  $('autofix-cancel').addEventListener('click', closeAutofix);
  $('autofix-mask').addEventListener('click', closeAutofix);
  $('autofix-ok').addEventListener('click', confirmAutofix);

  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    if (!$('autofix-dialog').classList.contains('hidden')) closeAutofix();
    else if (!$('confirm-dialog').classList.contains('hidden')) closeDeleteConfirm();
    else closeSheet();
  });
}

window.closeAutofix = closeAutofix;
window.closeDeleteConfirm = closeDeleteConfirm;
window.closeSheet = closeSheet;

bind();
render();
