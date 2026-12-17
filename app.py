# -*- coding: utf-8 -*-
"""音乐标签优选：去重 + 歌词封面修复 + 在线兜底补全（本地 Web 服务）。"""

import os
import sys
import json
import tempfile
import base64
import subprocess
import threading
import time
import traceback

from flask import Flask, request, jsonify, send_from_directory

import tags
import lyric_norm
import dedup
from backup import PROVIDER, _sniff_image

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, 'static')
PORT = int(os.environ.get('PORT', '5175'))

app = Flask(__name__, static_url_path='', static_folder=STATIC_DIR)

TASKS = {}
TASKS_LOCK = threading.Lock()
_task_seq = 0

TASK_DIR = os.environ.get('SK_TASK_DIR') or os.path.join(tempfile.gettempdir(), 'song-keeper-tasks')
TASKS_FILE = os.path.join(TASK_DIR, 'tasks.json')

FAIL_ACTS = {'failed', 'backup_failed', 'missing', 'cover_failed', 'cover_unsupported', 'lyric_missing'}
OK_ACTS = {'lyric_fixed', 'lrc', 'cover_from_file', 'lyric_backup', 'cover_backup',
           'deleted', 'cover_merged', 'lyric_merged'}

_PERSIST_FIELDS = ('id', 'name', 'kind', 'folder', 'paths', 'options', 'status',
                   'stage', 'done', 'total', 'current', 'results')


def _result_ok(res: dict) -> bool:
    acts = res.get('actions') or []
    if any(a in FAIL_ACTS for a in acts):
        return False
    return any(a in OK_ACTS for a in acts)


def _done_paths(tid: str) -> set:
    return {r.get('path') for r in TASKS[tid].get('results', []) if _result_ok(r)}


def _persist():
    try:
        os.makedirs(TASK_DIR, exist_ok=True)
        snapshot = []
        with TASKS_LOCK:
            for t in TASKS.values():
                item = {k: t.get(k) for k in _PERSIST_FIELDS}
                snapshot.append(item)
        tmp = TASKS_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(snapshot, f, ensure_ascii=False)
        os.replace(tmp, TASKS_FILE)
    except OSError:
        pass


def _load_tasks():
    global _task_seq
    if not os.path.isfile(TASKS_FILE):
        return
    try:
        with open(TASKS_FILE, 'r', encoding='utf-8') as f:
            snapshot = json.load(f)
    except (OSError, ValueError):
        return
    for item in snapshot:
        tid = item.get('id')
        if not tid:
            continue
        try:
            seq = int(tid.lstrip('t'))
            _task_seq = max(_task_seq, seq)
        except ValueError:
            pass
        done = int(item.get('done') or 0)
        total = int(item.get('total') or 0)
        prev = item.get('status')
        if prev in ('running', 'paused', 'stopped') and total and done < total:
            status = 'interrupted'
        else:
            status = prev if prev in ('done', 'stopped', 'interrupted') else 'done'
        TASKS[tid] = {
            'id': tid, 'name': item.get('name', ''), 'kind': item.get('kind', ''),
            'folder': item.get('folder', ''), 'paths': item.get('paths', []) or [],
            'options': item.get('options', {}) or {},
            'status': status, 'stage': item.get('stage', ''),
            'done': done, 'total': total, 'current': '',
            'results': item.get('results', []) or [], 'error': item.get('error', ''),
            'paused': False, 'stop': False, 'cancel_event': threading.Event(),
        }


def _create_task(name: str, kind: str, total: int, folder: str = '',
                 paths=None, options=None) -> str:
    global _task_seq
    with TASKS_LOCK:
        _task_seq += 1
        tid = f"t{_task_seq}"
        TASKS[tid] = {
            'id': tid, 'name': name, 'kind': kind, 'folder': folder,
            'paths': list(paths or []), 'options': dict(options or {}),
            'status': 'running', 'stage': '',
            'done': 0, 'total': total, 'current': '', 'results': [], 'error': '',
            'paused': False, 'stop': False, 'cancel_event': threading.Event(),
        }
    _persist()
    return tid


def _task_update(tid: str, **fields):
    with TASKS_LOCK:
        TASKS[tid].update(fields)


def _task_add_result(tid: str, res: dict):
    with TASKS_LOCK:
        TASKS[tid]['done'] += 1
        TASKS[tid]['results'].append(res)
    _persist()


def _task_gate(tid: str) -> bool:
    with TASKS_LOCK:
        if TASKS[tid].get('stop'):
            return False
        paused = TASKS[tid].get('paused', False)
    while paused:
        time.sleep(0.3)
        with TASKS_LOCK:
            if TASKS[tid].get('stop'):
                return False
            paused = TASKS[tid].get('paused', False)
    return True


def _finish_task(tid: str):
    with TASKS_LOCK:
        TASKS[tid]['status'] = 'stopped' if TASKS[tid].get('stop') else 'done'
        TASKS[tid]['current'] = ''
        TASKS[tid]['paused'] = False
    _persist()


def _restart_task(tid: str):
    t = TASKS.get(tid)
    if not t:
        return False, '任务不存在'
    kind = t.get('kind', '')
    folder = t.get('folder', '')
    paths = list(t.get('paths') or [])
    options = dict(t.get('options') or {})
    with TASKS_LOCK:
        t['stop'] = False
        t['paused'] = False
        t['current'] = ''
        t['status'] = 'running'
        t['cancel_event'] = threading.Event()

    if kind == 'fix':
        threading.Thread(target=_run_fix_task, args=(tid, paths, options), daemon=True).start()
    elif kind == 'delete':
        threading.Thread(target=_run_delete_task, args=(tid, paths, folder), daemon=True).start()
    elif kind == 'dedup':
        members, _ = _scan_members(folder)
        groups = _dup_groups(members)
        threading.Thread(target=_run_dedup_task, args=(tid, groups, folder), daemon=True).start()
    elif kind == 'autofix':
        members, _ = _scan_members(folder)
        wanted = set(paths)
        members = [m for m in members if m['path'] in wanted]
        cover, lyric, _ = _classify(members)
        groups = _dup_groups(members)
        threading.Thread(target=_run_autofix, args=(tid, cover, lyric, groups, options, folder),
                         daemon=True).start()
    else:
        return False, '未知任务类型，无法续跑'
    _persist()
    return True, ''


def _within(root: str, path: str) -> bool:
    if not root or not path:
        return False
    root_abs = os.path.abspath(root)
    path_abs = os.path.abspath(path)
    try:
        return os.path.commonpath([root_abs, path_abs]) == root_abs
    except ValueError:
        return False


def _stats(tracks, groups):
    no_lyric = no_cover = need_fix = instrumental = no_timestamp = 0
    for t in tracks:
        issues = set(t.get('issues', []))
        if {'no_lyric', 'placeholder'} & issues:
            no_lyric += 1
        if not t.get('has_cover'):
            no_cover += 1
        if lyric_norm.FIXABLE_ISSUES & issues:
            need_fix += 1
        if 'plain_text' in issues:
            no_timestamp += 1
        if 'instrumental' in issues:
            instrumental += 1
    duplicates = sum(1 for g in groups if g['size'] > 1)
    return {
        'total': len(tracks),
        'no_lyric': no_lyric,
        'no_cover': no_cover,
        'need_fix': need_fix,
        'no_timestamp': no_timestamp,
        'instrumental': instrumental,
        'duplicates': duplicates,
    }


@app.route('/')
def index():
    return send_from_directory(STATIC_DIR, 'index.html')


@app.route('/api/scan', methods=['POST'])
def api_scan():
    body = request.get_json(silent=True) or {}
    folder = (body.get('folder') or '').strip()
    recursive = bool(body.get('recursive', True))
    raw = tags.scan_folder(folder, recursive)
    tracks = [tags.inspect_track(p) for p in (x['path'] for x in raw)]
    members, groups = dedup.group_tracks(tracks)
    stats = _stats(members, groups)
    for t in members:
        t.pop('cover_bytes', None)
    return jsonify({'tracks': members, 'groups': groups, 'stats': stats})


@app.route('/api/inspect', methods=['POST'])
def api_inspect():
    body = request.get_json(silent=True) or {}
    path = (body.get('path') or '').strip()
    report = tags.inspect_track(path)
    cover_b64 = ''
    if report.get('has_cover'):
        audio, fmt = tags._open_audio(path)
        data, mime = tags.read_cover(audio, fmt)
        if data:
            cover_b64 = f"data:{mime};base64,{base64.b64encode(data).decode()}"
    report['cover_base64'] = cover_b64
    return jsonify(report)


@app.route('/api/cover/upload', methods=['POST'])
def api_cover_upload():
    path = (request.form.get('path') or '').strip()
    folder = (request.form.get('folder') or '').strip()
    f = request.files.get('file')
    if not path or f is None:
        return jsonify({'ok': False, 'error': '缺少曲目或图片文件'})
    if folder and not _within(folder, path):
        return jsonify({'ok': False, 'error': '路径不在扫描目录内'})
    data = f.read()
    mime, ok = _sniff_image(data)
    if not ok:
        return jsonify({'ok': False, 'error': '所选文件不是有效图片'})
    try:
        audio, fmt = tags._open_audio(path)
        written = tags.write_cover(audio, fmt, data, mime)
        if not written:
            return jsonify({'ok': False, 'error': '当前容器不支持该封面格式（M4A 仅支持 JPEG/PNG）'})
        audio.save()
        return jsonify({'ok': True, 'mime': mime, 'size': len(data)})
    except Exception as e:
        return jsonify({'ok': False, 'error': f'写入失败：{type(e).__name__}'})


@app.route('/api/diag/online', methods=['POST'])
def api_diag_online():
    import platform
    info = {'python': platform.python_version(), 'platform': sys.platform}
    try:
        import certifi
        ca_path = certifi.where()
        info['certifi_path'] = ca_path
        info['ca_exists'] = os.path.exists(ca_path)
    except Exception as e:
        info['certifi_path'] = f'未加载: {type(e).__name__}'
        info['ca_exists'] = False
    probes = []
    domains = {
        '咪咕': 'https://h5.nf.migu.cn/',
        '网易云': 'https://music.163.com/',
        '酷我': 'https://m.kuwo.cn/',
        'QQ音乐': 'https://y.qq.com/',
    }
    ua = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36'
    try:
        import requests
        for name, url in domains.items():
            try:
                resp = requests.get(url, timeout=(4, 8), headers={'User-Agent': ua})
                probes.append({'source': name, 'ok': True, 'detail': f'HTTP {resp.status_code}'})
            except Exception as e:
                probes.append({'source': name, 'ok': False, 'detail': f'{type(e).__name__}: {str(e)[:120]}'})
    except Exception as e:
        probes.append({'source': 'requests', 'ok': False, 'detail': f'导入失败 {type(e).__name__}'})
    info['probes'] = probes
    try:
        r = PROVIDER.fetch('晴天', '周杰伦', want_lyric=True, want_cover=True)
        info['fetch'] = {
            'lyric_len': len(r['lyric']),
            'cover_bytes': len(r['cover_bytes']) if r['cover_bytes'] else 0,
            'cover_mime': r.get('cover_mime', ''),
            'cover_url': r.get('cover_url', ''),
            'source': r['source'],
            'search_fail': r.get('search_fail', ''),
            'cover_fail': r.get('cover_fail', ''),
        }
    except Exception as e:
        info['fetch'] = {'error': f'{type(e).__name__}: {str(e)[:160]}'}
    return jsonify({'ok': True, 'info': info})


def _process_one(path: str, options: dict, cancel_event=None) -> dict:
    report = tags.inspect_track(path)
    report['actions'] = []
    if report.get('error'):
        report['actions'].append('failed')
        return report
    audio, fmt = tags._open_audio(path)
    title, artist = report.get('title', ''), report.get('artist', '')
    target_lyric = report['lyric']
    if options.get('use_lrc'):
        lrc = tags.find_external_lrc(path)
        if lrc:
            target_lyric = lrc
            report['actions'].append('lrc')
    if options.get('fix_lyric'):
        if target_lyric and not lyric_norm.is_instrumental(target_lyric):
            if target_lyric != report['raw_lyric']:
                report['actions'].append('lyric_fixed')
            if not options.get('dry_run'):
                tags.write_lyric(audio, fmt, target_lyric)
                report['lyric'] = target_lyric
        elif not target_lyric:
            report['actions'].append('lyric_missing')
    if options.get('embed_cover') and not report['has_cover']:
        cover_bytes, mime = tags.find_external_cover(path)
        if cover_bytes:
            if not options.get('dry_run'):
                tags.write_cover(audio, fmt, cover_bytes, mime)
            report['has_cover'] = True
            report['cover_mime'] = mime
            report['cover_size'] = len(cover_bytes)
            report['actions'].append('cover_from_file')
    if options.get('backup_fill'):
        need_lyric = not report['has_lyric']
        need_timeline = bool(options.get('timeline')) and report.get('has_lyric') \
            and not report.get('has_timestamp')
        need_cover = not report['has_cover']
        if need_lyric or need_timeline or need_cover:
            fetched = PROVIDER.fetch(title, artist,
                                     want_lyric=(need_lyric or need_timeline),
                                     want_cover=need_cover,
                                     need_timeline=need_timeline,
                                     cancel_event=cancel_event)
            if (need_lyric or need_timeline) and fetched['lyric']:
                accept = True
                if need_timeline and not lyric_norm.has_timestamp(fetched['lyric']):
                    accept = False
                if accept:
                    if not options.get('dry_run'):
                        tags.write_lyric(audio, fmt, fetched['lyric'])
                    report['has_lyric'] = True
                    report['lyric'] = fetched['lyric']
                    report['actions'].append('lyric_backup')
                    report['backup_source'] = fetched['source']
                    report['matched_name'] = fetched['matched_name']
                    report['matched_artist'] = fetched['matched_artist']
                else:
                    report['actions'].append('timeline_kept')
            elif need_lyric:
                report['actions'].append('backup_failed')
            if need_cover:
                if fetched['cover_bytes']:
                    if not options.get('dry_run'):
                        written = tags.write_cover(audio, fmt, fetched['cover_bytes'],
                                                   fetched['cover_mime'])
                    else:
                        written = True
                    if written:
                        report['has_cover'] = True
                        report['cover_mime'] = fetched['cover_mime']
                        report['cover_size'] = len(fetched['cover_bytes'])
                        report['actions'].append('cover_backup')
                    else:
                        report['actions'].append('cover_unsupported')
                        report['cover_fail'] = '当前音频容器不支持内嵌该封面格式'
                else:
                    report['actions'].append('cover_failed')
                    report['cover_fail'] = fetched.get('cover_fail', '')
        if not report.get('error'):
            reasons = []
            if 'cover_failed' in report['actions']:
                reasons.append(f"封面：{fetched.get('cover_fail') or fetched.get('search_fail') or '在线未取到封面'}")
            if 'backup_failed' in report['actions'] or 'lyric_missing' in report['actions']:
                reasons.append(f"歌词：{fetched.get('search_fail') or '在线未取到歌词'}")
            if reasons:
                report['error'] = '；'.join(reasons)
    if not options.get('dry_run'):
        audio.save()
    cleaned = report.get('lyric', '')
    issues = lyric_norm.detect_issues(cleaned, cleaned)
    if report['has_cover']:
        issues = [i for i in issues if i != 'no_cover']
    report['issues'] = issues
    report['issue_labels'] = [lyric_norm.describe_issue(i) for i in issues]
    report['has_timestamp'] = lyric_norm.has_timestamp(cleaned)
    report['lyric_format'] = lyric_norm.lyric_format(cleaned)
    report['time_lines'] = lyric_norm.count_timestamp_lines(cleaned)
    report['line_count'] = len([ln for ln in cleaned.split('\n') if ln.strip()])
    report['ok'] = not (lyric_norm.FIXABLE_ISSUES & set(issues))
    return report


def _run_fix_task(tid: str, paths: list, options: dict):
    done = _done_paths(tid)
    for path in paths:
        if path in done:
            continue
        if not _task_gate(tid):
            break
        _task_update(tid, current=path)
        try:
            res = _process_one(path, options, TASKS[tid]['cancel_event'])
        except Exception:
            res = {'path': path, 'actions': ['failed'], 'error': traceback.format_exc(limit=3)}
        _task_add_result(tid, res)
    _finish_task(tid)


@app.route('/api/fix', methods=['POST'])
def api_fix():
    body = request.get_json(silent=True) or {}
    paths = body.get('paths') or []
    folder = (body.get('folder') or '').strip()
    options = body.get('options') or {}
    if not paths:
        return jsonify({'started': False, 'error': '未选择曲目'})
    if options.get('embed_cover') and not options.get('fix_lyric'):
        name = '内嵌封面'
    elif options.get('fix_lyric'):
        name = '修复歌词'
    else:
        name = '标签修复'
    tid = _create_task(name, 'fix', len(paths), folder=folder, paths=paths, options=options)
    threading.Thread(target=_run_fix_task, args=(tid, paths, options), daemon=True).start()
    return jsonify({'started': True, 'task_id': tid, 'total': len(paths)})


def _run_delete_task(tid: str, paths: list, folder: str):
    done = _done_paths(tid)
    for path in paths:
        if path in done:
            continue
        if not _task_gate(tid):
            break
        _task_update(tid, current=path)
        try:
            if not _within(folder, path):
                res = {'path': path, 'actions': ['failed'], 'error': '路径不在扫描目录内'}
            else:
                action, err = tags.delete_track(path)
                res = {'path': path, 'actions': [action], 'error': err}
        except Exception:
            res = {'path': path, 'actions': ['failed'], 'error': traceback.format_exc(limit=3)}
        _task_add_result(tid, res)
    _finish_task(tid)


@app.route('/api/delete', methods=['POST'])
def api_delete():
    body = request.get_json(silent=True) or {}
    paths = body.get('paths') or []
    folder = (body.get('folder') or '').strip()
    if not paths:
        return jsonify({'started': False, 'error': '未选择曲目'})
    tid = _create_task('批量删除', 'delete', len(paths), folder=folder, paths=paths)
    threading.Thread(target=_run_delete_task, args=(tid, paths, folder), daemon=True).start()
    return jsonify({'started': True, 'task_id': tid, 'total': len(paths)})


def _process_dedup_groups(tid, groups, folder):
    done = _done_paths(tid)
    for g in groups:
        best, rejects = g['best'], g['rejects']
        try:
            merged = _merge_group(best, rejects)
        except Exception:
            merged = ['merge_failed']
        for path in rejects:
            if path in done:
                continue
            if not _task_gate(tid):
                break
            _task_update(tid, stage='去重清理', current=path)
            try:
                if not _within(folder, path):
                    res = {'path': path, 'actions': ['failed'], 'error': '路径不在扫描目录内'}
                else:
                    action, err = tags.delete_track(path)
                    res = {'path': path, 'actions': merged + [action], 'error': err}
            except Exception:
                res = {'path': path, 'actions': ['failed'], 'error': traceback.format_exc(limit=3)}
            _task_add_result(tid, res)


def _run_dedup_task(tid, groups, folder):
    _process_dedup_groups(tid, groups, folder)
    _finish_task(tid)


def _dup_groups(members):
    by_id = {}
    for t in members:
        if (t.get('group_size') or 1) > 1:
            by_id.setdefault(t.get('group_id'), []).append(t)
    groups = []
    for _gid, ms in by_id.items():
        best = next((m for m in ms if m.get('is_best')), ms[0])
        rejects = [m['path'] for m in ms if m['path'] != best['path']]
        if rejects:
            groups.append({'best': best['path'], 'rejects': rejects})
    return groups


def _merge_group(best_path: str, reject_paths: list) -> list:
    actions = []
    b_audio = b_fmt = None
    try:
        b_audio, b_fmt = tags._open_audio(best_path)
        b_rep = tags.inspect_track(best_path)
        need_cover = not b_rep['has_cover']
        need_lyric = (not b_rep['has_lyric']) or (not b_rep['has_timestamp'])
        for rp in reject_paths:
            r_audio = r_fmt = None
            try:
                r_audio, r_fmt = tags._open_audio(rp)
                r_rep = tags.inspect_track(rp)
                if need_cover and r_rep['has_cover']:
                    cbytes, cmime = tags.read_cover(r_audio, r_fmt)
                    if cbytes:
                        tags.write_cover(b_audio, b_fmt, cbytes, cmime)
                        actions.append('cover_merged')
                        need_cover = False
                if need_lyric and r_rep['has_lyric'] and r_rep['has_timestamp']:
                    rlyric = tags.read_lyric(r_audio, r_fmt)
                    if rlyric:
                        tags.write_lyric(b_audio, b_fmt, rlyric)
                        actions.append('lyric_merged')
                        need_lyric = False
            except Exception:
                continue
            finally:
                if r_audio is not None:
                    try: r_audio.close()
                    except Exception: pass
        if actions:
            b_audio.save()
    except Exception:
        actions.append('merge_failed')
    finally:
        if b_audio is not None:
            try: b_audio.close()
            except Exception: pass
    return actions


@app.route('/api/dedup', methods=['POST'])
def api_dedup():
    body = request.get_json(silent=True) or {}
    folder = (body.get('folder') or '').strip()
    if not folder:
        return jsonify({'started': False, 'error': '未选择文件夹'})
    members, _ = _scan_members(folder)
    groups = _dup_groups(members)
    if not groups:
        return jsonify({'started': False, 'error': '当前没有重复冗余副本'})
    total = sum(len(g['rejects']) for g in groups)
    member_paths = [m['path'] for m in members]
    tid = _create_task('去重清理', 'dedup', total, folder=folder, paths=member_paths)
    threading.Thread(target=_run_dedup_task, args=(tid, groups, folder), daemon=True).start()
    return jsonify({'started': True, 'task_id': tid, 'total': total})


@app.route('/api/progress')
def api_progress():
    with TASKS_LOCK:
        tasks = [{k: v for k, v in t.items() if k != 'cancel_event'}
                 for t in TASKS.values()]
    return jsonify({'tasks': tasks})


@app.route('/api/task/<tid>/pause', methods=['POST'])
def api_task_pause(tid):
    t = TASKS.get(tid)
    if not t:
        return jsonify({'ok': False, 'error': '任务不存在'})
    with TASKS_LOCK:
        t['paused'] = True
        t['status'] = 'paused'
    return jsonify({'ok': True})


@app.route('/api/task/<tid>/resume', methods=['POST'])
def api_task_resume(tid):
    t = TASKS.get(tid)
    if not t:
        return jsonify({'ok': False, 'error': '任务不存在'})
    if t['status'] == 'paused':
        with TASKS_LOCK:
            t['paused'] = False
            t['status'] = 'running'
        _persist()
        return jsonify({'ok': True, 'resumed': True})
    if t['status'] == 'interrupted':
        ok, err = _restart_task(tid)
        return jsonify({'ok': ok, 'error': err or '', 'resumed': True})
    return jsonify({'ok': False, 'error': '当前状态不可继续'})


@app.route('/api/task/<tid>/stop', methods=['POST'])
def api_task_stop(tid):
    t = TASKS.get(tid)
    if not t:
        return jsonify({'ok': False, 'error': '任务不存在'})
    with TASKS_LOCK:
        t['stop'] = True
        t['paused'] = False
        t['cancel_event'].set()
    return jsonify({'ok': True})


@app.route('/api/task/<tid>/delete', methods=['POST'])
def api_task_delete(tid):
    t = TASKS.get(tid)
    if not t:
        return jsonify({'ok': False, 'error': '任务不存在'})
    if t['status'] in ('running', 'paused'):
        return jsonify({'ok': False, 'error': '任务进行中，无法删除；请先终止'})
    with TASKS_LOCK:
        TASKS.pop(tid, None)
    _persist()
    return jsonify({'ok': True})


@app.route('/api/tasks/clear', methods=['POST'])
def api_tasks_clear():
    body = request.get_json(silent=True) or {}
    clear_all = bool(body.get('all'))
    with TASKS_LOCK:
        if clear_all:
            removed = len(TASKS)
            TASKS.clear()
        else:
            done_ids = [k for k, v in TASKS.items() if v['status'] in ('done', 'stopped')]
            removed = len(done_ids)
            for k in done_ids:
                TASKS.pop(k, None)
    _persist()
    return jsonify({'ok': True, 'removed': removed})


def _scan_members(folder: str):
    raw = tags.scan_folder(folder, True)
    tracks = [tags.inspect_track(p) for p in (x['path'] for x in raw)]
    members, groups = dedup.group_tracks(tracks)
    for t in members:
        t.pop('cover_bytes', None)
    return members, groups


def _classify(members):
    cover, lyric, dup = [], [], []
    for t in members:
        issues = set(t.get('issues', []))
        instrumental = 'instrumental' in issues
        if not t.get('has_cover'):
            cover.append(t['path'])
        if not instrumental and ((lyric_norm.FIXABLE_ISSUES & issues) or not t.get('has_lyric')):
            lyric.append(t['path'])
        if (t.get('group_size') or 1) > 1 and not t.get('is_best'):
            dup.append(t['path'])
    return cover, lyric, dup


def _brief(members, paths):
    wanted = set(paths)
    out = []
    for t in members:
        if t['path'] in wanted:
            out.append({'path': t['path'], 'title': t.get('title') or '', 'artist': t.get('artist') or ''})
    return out


@app.route('/api/autofix/plan', methods=['POST'])
def api_autofix_plan():
    body = request.get_json(silent=True) or {}
    folder = (body.get('folder') or '').strip()
    paths = body.get('paths') or []
    if not folder:
        return jsonify({'error': '未选择文件夹'})
    if not paths:
        return jsonify({'error': '请先勾选要一键修复的曲目'})
    members, _ = _scan_members(folder)
    wanted = set(paths)
    members = [t for t in members if t['path'] in wanted]
    cover, lyric, dup = _classify(members)
    return jsonify({
        'counts': {'cover': len(cover), 'lyric': len(lyric), 'dup': len(dup)},
        'cover': _brief(members, cover),
        'lyric': _brief(members, lyric),
        'dup': _brief(members, dup),
    })


def _run_autofix(tid, cover, lyric, dup_groups, options, folder):
    done = _done_paths(tid)
    for path in cover:
        if path in done:
            continue
        if not _task_gate(tid):
            break
        _task_update(tid, stage='内嵌封面', current=path)
        try:
            res = _process_one(path, {**options, 'embed_cover': True, 'fix_lyric': False, 'use_lrc': False},
                              TASKS[tid]['cancel_event'])
        except Exception:
            res = {'path': path, 'actions': ['failed'], 'error': traceback.format_exc(limit=3)}
        _task_add_result(tid, res)
    for path in lyric:
        if path in done:
            continue
        if not _task_gate(tid):
            break
        _task_update(tid, stage='修复歌词', current=path)
        try:
            res = _process_one(path, {**options, 'embed_cover': False, 'fix_lyric': True},
                              TASKS[tid]['cancel_event'])
        except Exception:
            res = {'path': path, 'actions': ['failed'], 'error': traceback.format_exc(limit=3)}
        _task_add_result(tid, res)
    _process_dedup_groups(tid, dup_groups, folder)
    _finish_task(tid)
    with TASKS_LOCK:
        if TASKS[tid]['status'] != 'stopped':
            TASKS[tid]['stage'] = '完成'


@app.route('/api/autofix', methods=['POST'])
def api_autofix():
    body = request.get_json(silent=True) or {}
    folder = (body.get('folder') or '').strip()
    paths = body.get('paths') or []
    options = body.get('options') or {}
    if not folder:
        return jsonify({'started': False, 'error': '未选择文件夹'})
    if not paths:
        return jsonify({'started': False, 'error': '请先勾选要一键修复的曲目'})
    members, _ = _scan_members(folder)
    wanted = set(paths)
    members = [t for t in members if t['path'] in wanted]
    cover, lyric, _ = _classify(members)
    dup_groups = _dup_groups(members)
    dup_count = sum(len(g['rejects']) for g in dup_groups)
    total = len(cover) + len(lyric) + dup_count
    if total == 0:
        return jsonify({'started': False, 'error': '所选曲目没有需要修复或去重的问题'})
    tid = _create_task('一键修复', 'autofix', total, folder=folder, paths=paths, options=options)
    threading.Thread(
        target=_run_autofix, args=(tid, cover, lyric, dup_groups, options, folder),
        daemon=True).start()
    return jsonify({'started': True, 'task_id': tid, 'total': total,
                    'counts': {'cover': len(cover), 'lyric': len(lyric), 'dup': dup_count}})


def _resource_path(rel: str) -> str:
    if getattr(sys, 'frozen', False):
        return os.path.join(sys._MEIPASS, rel)
    return os.path.join(BASE_DIR, rel)


@app.route('/api/pick-folder', methods=['POST'])
def api_pick_folder():
    try:
        ps1 = _resource_path(os.path.join('tools', 'pickfolder.ps1'))
        proc = subprocess.run(
            ['powershell', '-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-File', ps1],
            capture_output=True, text=True, timeout=180,
        )
        lines = [ln.strip() for ln in (proc.stdout or '').splitlines() if ln.strip()]
        folder = lines[-1] if lines else ''
        if not folder and proc.returncode != 0:
            err = (proc.stderr or '').strip().splitlines()
            return jsonify({'folder': '', 'error': '目录选择器启动失败：' + (err[-1] if err else f'退出码 {proc.returncode}')})
        return jsonify({'folder': folder})
    except Exception as e:
        return jsonify({'folder': '', 'error': '目录选择器不可用，可直接在输入框粘贴路径：' + str(e)})


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=PORT, debug=False, threaded=True)
