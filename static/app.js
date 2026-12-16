/* ============ 状态 ============ */
const state = {
  tracks: [],
  groups: [],
  stats: {},
  selected: new Set(),
  filter: 'all',
  current: null,       // 抽屉当前曲目 path
  pollTimer: null,
};

const ISSUE_META = {
  literal_escape: { cls: 'warn', label: '换行写成字面 \\n' },
  placeholder:    { cls: 'bad',  label: '歌词空占位' },
  no_lyric:       { cls: 'bad',  label: '未内嵌歌词' },
  instrumental:   { cls: 'cover',label: '纯音乐' },
  plain_text:     { cls: 'neutral', label: '纯文本歌词' },
  blank_heavy:    { cls: 'warn', label: '空行重复' },
  read_error:     { cls: 'bad',  label: '读取失败' },
};

const FILTERS = [
  { key: 'all', label: '全部' },
  { key: 'duplicate', label: '重复' },
  { key: 'no_lyric', label: '缺歌词' },
  { key: 'no_cover', label: '缺封面' },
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
    { num: s.no_cover || 0, label: '缺封面', cls: 'c-blue' },
    { num: s.need_fix || 0, label: '需修复', cls: 'c-orange' },
    { num: s.instrumental || 0, label: '纯音乐', cls: 'c-green' },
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

function matchFilter(t) {
  switch (state.filter) {
    case 'duplicate': return (t.group_size || 1) > 1;
    case 'no_lyric': return !t.has_lyric;
    case 'no_cover': return !t.has_cover;
    default: return true;
  }
}

function fmtQuality(t) {
  const parts = [];
  if (t.format) parts.push(t.format.toUpperCase());
  if (t.bitrate) parts.push(t.bitrate + ' kbps');
  if (t.sample_rate) parts.push((t.sample_rate / 1000).toFixed(1) + ' kHz');
  if (t.lossless) parts.push('无损');
  return parts.join(' · ');
}

function issueChips(t) {
  return (t.issues || []).map(i => {
    const m = ISSUE_META[i] || { cls: 'neutral', label: i };
    return `<span class="chip ${m.cls}">${escapeHtml(m.label)}</span>`;
  }).join('');
}

function renderList() {
  const list = $('track-list');
  const visible = state.tracks.filter(matchFilter);
  $('empty').classList.toggle('hidden', state.tracks.length > 0);

  if (!visible.length) { list.innerHTML = ''; return; }

  // 按 group_id 分组
  const byGroup = new Map();
  visible.forEach(t => {
    const g = byGroup.get(t.group_id);
    if (g) g.push(t); else byGroup.set(t.group_id, [t]);
  });

  list.innerHTML = [...byGroup.entries()].map(([gid, members]) => {
    const g = state.groups.find(x => x.group_id === gid) || {};
    const head = `
      <div class="group-head">
        <span class="group-title">${escapeHtml(g.title || members[0].title)}</span>
        <span class="group-meta">${escapeHtml(g.artist || members[0].artist || '')}</span>
        ${members.length > 1 ? `<span class="group-badge">重复 ${members.length} 首</span>` : ''}
      </div>`;
    const rows = members.map(rowHtml).join('');
    return `<div class="group">${head}${rows}</div>`;
  }).join('');

  list.querySelectorAll('.track-row').forEach(row => {
    row.addEventListener('click', () => openSheet(row.dataset.path));
    const cb = row.querySelector('.track-check');
    cb.addEventListener('click', e => {
      e.stopPropagation();
      toggleSelect(cb.dataset.path, cb.checked);
    });
  });
}

function rowHtml(t) {
  const checked = state.selected.has(t.path) ? 'checked' : '';
  const tags = [];
  if (t.format) tags.push(`<span class="tag fmt">${escapeHtml(fmtQuality(t))}</span>`);
  if (t.is_best) tags.push(`<span class="tag best">最佳版本</span>`);
  if ((t.group_size || 1) > 1 && !t.is_best) tags.push(`<span class="tag duplicate">重复</span>`);

  return `
  <div class="track-row ${t.is_best ? 'best' : ''} ${state.selected.has(t.path) ? 'selected' : ''}" data-path="${escapeHtml(t.path)}">
    <input type="checkbox" class="track-check" data-path="${escapeHtml(t.path)}" ${checked}>
    <div class="track-cover">♪</div>
    <div class="track-main">
      <div class="track-title">${escapeHtml(t.title)}</div>
      <div class="track-artist">${escapeHtml(t.artist || '未知艺人')}</div>
    </div>
    <div class="track-side">
      <div class="track-tags">${tags.join('')}</div>
      <div class="status-dots">
        <span class="dot ${t.has_lyric ? 'on' : 'off'}">词</span>
        <span class="dot ${t.has_cover ? 'on' : 'off'}">封面</span>
      </div>
      <div class="chips">${issueChips(t)}</div>
    </div>
  </div>`;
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
  const ACTIONS_OK = new Set(['lyric_fixed', 'lrc', 'cover_from_file', 'lyric_backup', 'cover_backup']);
  let ok = 0, backup = 0, fail = 0;
  results.forEach(r => {
    const acts = r.actions || [];
    if (acts.includes('failed') || acts.includes('backup_failed')) { fail++; return; }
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
    $('sheet-chips').innerHTML = issueChips(t);
    $('sheet-mask').classList.remove('hidden');
    $('sheet').classList.remove('hidden');
  } catch (e) { toast('读取详情失败：' + e.message); }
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

  $('btn-fix-lyric').addEventListener('click', batchFixLyric);
  $('btn-embed-cover').addEventListener('click', batchEmbedCover);

  $('sheet-close').addEventListener('click', closeSheet);
  $('sheet-mask').addEventListener('click', closeSheet);
  $('sheet-fix-lyric').addEventListener('click', sheetFixLyric);
  $('sheet-embed-cover').addEventListener('click', sheetEmbedCover);
  $('sheet-backup').addEventListener('click', sheetBackup);

  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeSheet(); });
}

bind();
render();
