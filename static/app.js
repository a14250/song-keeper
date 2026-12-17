/* ============ 状态 ============ */
const state = {
  tracks: [],
  groups: [],
  stats: {},
  selected: new Set(),
  filter: 'all',
  query: '',
  sort: 'title',
  current: null,       // 抽屉当前曲目 path
  pollTimer: null,
};

// 与后端 lyric_norm.FIXABLE_ISSUES 对齐：视为「需要修复」的问题标签
const FIXABLE_ISSUES = new Set([
  'wrapped_list', 'literal_escape', 'placeholder',
  'no_lyric', 'plain_text', 'blank_heavy', 'read_error',
]);

const ISSUE_META = {
  wrapped_list:    { cls: 'warn', label: '列表包裹需拆解' },
  literal_escape:  { cls: 'warn', label: '换行写成字面 \\n' },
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

function toast(msg) {
  const t = $('toast');
  t.textContent = msg;
  t.classList.remove('hidden');
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.add('hidden'), 2200);
}

/* ============ 扫描 ============ */
async function scanFolder() {
  const folder = $('folder-input').value.trim();
  if (!folder) { toast('请先选择歌曲文件夹'); return; }
  $('btn-scan').disabled = true;
  setPanelRunning('正在扫描…');
  try {
    const resp = await fetch('/api/scan', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ folder, recursive: true }),
    });
    const data = await resp.json();
    state.tracks = data.tracks || [];
    state.groups = data.groups || [];
    state.stats = data.stats || {};
    state.selected.clear();
    render();
    if (!state.tracks.length) toast('该文件夹内未找到可识别的音频');
  } catch (e) {
    toast('扫描失败：' + e.message);
  } finally {
    $('btn-scan').disabled = false;
    hidePanelIfIdle();
  }
}

async function pickFolder() {
  try {
    const resp = await fetch('/api/pick-folder', { method: 'POST' });
    const data = await resp.json();
    if (data.folder) { $('folder-input').value = data.folder; scanFolder(); }
    else if (data.error) toast('目录选择器不可用：' + data.error);
  } catch (e) { toast('打开目录选择失败：' + e.message); }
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
  // 按重复组聚合：同一首歌的多个版本归在一组，最佳版本排前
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
  const problemTracks = visible.filter(isProblem);

  // 问题分区（平铺，便于优先处理）
  const pSection = $('problem-section');
  if (problemTracks.length) {
    pSection.classList.remove('hidden');
    $('problem-count').textContent = problemTracks.length;
    $('problem-list').innerHTML = problemTracks.map(rowHtml).join('');
  } else {
    pSection.classList.add('hidden');
    $('problem-list').innerHTML = '';
  }

  // 全量分区（按重复组一一对应归并）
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
  const head = dup ? `
    <div class="dup-group-head">
      <div class="dup-group-title">${escapeHtml(best.title)}</div>
      <div class="dup-group-meta">${escapeHtml(best.artist || '未知艺人')} · ${members.length} 个版本</div>
      <span class="group-badge">重复组</span>
    </div>` : '';
  return `<div class="dup-group">${head}${members.map(rowHtml).join('')}</div>`;
}

function rowHtml(t) {
  const checked = state.selected.has(t.path) ? 'checked' : '';
  const tags = [];
  if (t.is_best) tags.push(`<span class="tag best">最佳版本</span>`);
  if ((t.group_size || 1) > 1 && !t.is_best) tags.push(`<span class="tag duplicate">重复</span>`);

  return `
  <div class="track-row ${t.is_best ? 'best' : ''} ${state.selected.has(t.path) ? 'selected' : ''}" data-path="${escapeHtml(t.path)}">
    <input type="checkbox" class="track-check" data-path="${escapeHtml(t.path)}" ${checked}>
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
}

/* ============ 选择 ============ */
function toggleSelect(path, on) {
  if (on) state.selected.add(path); else state.selected.delete(path);
  renderList();
  renderSelected();
}

function renderSelected() {
  const n = state.selected.size;
  $('selected-count').textContent = n ? `已选 ${n} 首` : '未选择';
  $('check-all').checked = state.tracks.length > 0 && n === state.tracks.length;
}

function toggleAll(on) {
  state.tracks.forEach(t => on ? state.selected.add(t.path) : state.selected.delete(t.path));
  renderList();
  renderSelected();
}

/* ============ 批量修复 ============ */
function collectPaths() {
  return [...state.selected];
}

async function runFix(paths, options) {
  if (!paths.length) { toast('请先勾选要处理的曲目'); return false; }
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

/* ============ 批量删除（二次确认） ============ */
let pendingDelete = [];

function openDeleteConfirm(paths) {
  pendingDelete = [...paths];
  if (!pendingDelete.length) { toast('请先勾选要删除的曲目'); return; }
  $('confirm-title').textContent = pendingDelete.length > 1
    ? `确认删除 ${pendingDelete.length} 首歌曲？` : '确认删除这首歌曲？';
  $('confirm-desc').textContent = '删除后将从列表移除；勾选备份可先移入回收站目录，避免误删。';
  $('confirm-list').innerHTML = pendingDelete.map(p => {
    const t = state.tracks.find(x => x.path === p);
    const name = t ? `${t.title} · ${t.artist || '未知艺人'}` : p;
    return `<li class="confirm-item">${escapeHtml(name)}</li>`;
  }).join('');
  $('confirm-backup').checked = true;
  $('confirm-mask').classList.remove('hidden');
  $('confirm-dialog').classList.remove('hidden');
}

function closeDeleteConfirm() {
  pendingDelete = [];
  $('confirm-mask').classList.add('hidden');
  $('confirm-dialog').classList.add('hidden');
}

async function confirmDelete() {
  const backup = $('confirm-backup').checked;
  const paths = pendingDelete;
  closeDeleteConfirm();
  if (!paths.length) return;
  try {
    const resp = await fetch('/api/delete', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ folder: $('folder-input').value.trim(), paths, backup }),
    });
    const data = await resp.json();
    if (!data.started) { toast(data.error || '未启动'); return; }
    startPoll();
  } catch (e) {
    toast('删除请求失败：' + e.message);
  }
}

function batchDelete() { openDeleteConfirm(collectPaths()); }

function sheetDelete() { if (state.current) openDeleteConfirm([state.current]); }

/* ============ 进度轮询 ============ */
function setPanelRunning(label) {
  $('progress-panel').classList.remove('hidden');
  $('progress-label').textContent = label;
  $('progress-spinner').classList.remove('hidden');
}

function startPoll() {
  if (state.pollTimer) clearTimeout(state.pollTimer);
  const tick = async () => {
    const resp = await fetch('/api/progress');
    const p = await resp.json();
    renderProgress(p);
    if (p.running) {
      state.pollTimer = setTimeout(tick, 600);
    } else {
      state.pollTimer = null;
      summarizeResults(p.results || []);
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
  } catch (e) { /* 静默：列表保留旧状态 */ }
}

function renderProgress(p) {
  $('progress-panel').classList.remove('hidden');
  $('progress-done').textContent = p.done;
  $('progress-total').textContent = p.total;
  const pct = p.total ? Math.round((p.done / p.total) * 100) : 0;
  $('progress-bar').style.width = pct + '%';
  $('progress-current').textContent = p.running ? shortName(p.current) : '';
  $('progress-label').textContent = p.running ? '正在处理…' : '处理完成';
  $('progress-spinner').classList.toggle('hidden', !p.running);
}

function summarizeResults(results) {
  const ACTIONS_OK = new Set(['lyric_fixed', 'lrc', 'cover_from_file', 'lyric_backup', 'cover_backup', 'trashed', 'deleted']);
  let ok = 0, backup = 0, fail = 0;
  results.forEach(r => {
    const acts = r.actions || [];
    if (acts.includes('failed') || acts.includes('backup_failed') || acts.includes('missing')) { fail++; return; }
    if (acts.includes('lyric_backup') || acts.includes('cover_backup')) backup++;
    if (acts.some(a => ACTIONS_OK.has(a))) ok++;
  });
  const box = $('progress-summary');
  box.classList.remove('hidden');
  box.innerHTML = `
    <span class="summary-chip ok">成功 ${ok}</span>
    ${backup ? `<span class="summary-chip backup">在线补全 ${backup}</span>` : ''}
    ${fail ? `<span class="summary-chip fail">失败 ${fail}</span>` : ''}`;
}

function hidePanelIfIdle() {
  if (!state.pollTimer) $('progress-panel').classList.add('hidden');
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

/* ============ 事件绑定 ============ */
function bind() {
  $('btn-scan').addEventListener('click', scanFolder);
  $('folder-input').addEventListener('keydown', e => { if (e.key === 'Enter') scanFolder(); });
  $('btn-browse').addEventListener('click', pickFolder);

  $('check-all').addEventListener('change', e => toggleAll(e.target.checked));
  $('filters').addEventListener('click', e => {
    const chip = e.target.closest('.filter-chip');
    if (!chip) return;
    state.filter = chip.dataset.filter;
    renderFilters(); renderList();
  });

  $('search-input').addEventListener('input', e => {
    state.query = e.target.value;
    renderList();
  });
  $('sort-select').addEventListener('change', e => {
    state.sort = e.target.value;
    renderList();
  });

  $('btn-fix-lyric').addEventListener('click', batchFixLyric);
  $('btn-embed-cover').addEventListener('click', batchEmbedCover);
  $('btn-delete').addEventListener('click', batchDelete);

  $('sheet-close').addEventListener('click', closeSheet);
  $('sheet-mask').addEventListener('click', closeSheet);
  $('sheet-fix-lyric').addEventListener('click', sheetFixLyric);
  $('sheet-embed-cover').addEventListener('click', sheetEmbedCover);
  $('sheet-backup').addEventListener('click', sheetBackup);
  $('sheet-delete').addEventListener('click', sheetDelete);

  $('confirm-cancel').addEventListener('click', closeDeleteConfirm);
  $('confirm-mask').addEventListener('click', closeDeleteConfirm);
  $('confirm-ok').addEventListener('click', confirmDelete);

  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    if (!$('confirm-dialog').classList.contains('hidden')) closeDeleteConfirm();
    else closeSheet();
  });
}

bind();
render();
