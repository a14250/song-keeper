# -*- coding: utf-8 -*-
"""歌曲优选去重 + 歌词封面修复 + 在线兜底补全（本地 Web 服务）。"""

import os
import base64
import threading
import time
import traceback

from flask import Flask, request, jsonify, send_from_directory

import tags
import lyric_norm
import dedup
from backup import PROVIDER

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, 'static')
PORT = int(os.environ.get('PORT', '5175'))

app = Flask(__name__, static_url_path='', static_folder=STATIC_DIR)

# 批量修复的全局进度状态（后台线程写，前端轮询读）
STATE = {
    'running': False,
    'done': 0,
    'total': 0,
    'current': '',
    'results': [],
}
STATE_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# 路径安全校验
# ---------------------------------------------------------------------------

def _within(root: str, path: str) -> bool:
    """判断 path 是否位于 root 目录之内（防越界删除）。"""
    if not root or not path:
        return False
    root_abs = os.path.abspath(root)
    path_abs = os.path.abspath(path)
    try:
        return os.path.commonpath([root_abs, path_abs]) == root_abs
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# 统计
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------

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
    # 列表不回传封面字节，避免 payload 过大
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


def _process_one(path: str, options: dict) -> dict:
    """单首修复 / 内嵌，返回带 actions 的报告。"""
    report = tags.inspect_track(path)
    report['actions'] = []
    if report.get('error'):
        report['actions'].append('failed')
        return report

    audio, fmt = tags._open_audio(path)
    title, artist = report.get('title', ''), report.get('artist', '')

    # ---- 1. 本地 .lrc 覆盖 ----
    target_lyric = report['lyric']
    if options.get('use_lrc'):
        lrc = tags.find_external_lrc(path)
        if lrc:
            target_lyric = lrc
            report['actions'].append('lrc')

    # ---- 2. 本地清洗歌词回写 ----
    if options.get('fix_lyric'):
        if target_lyric and not lyric_norm.is_instrumental(target_lyric):
            if target_lyric != report['raw_lyric']:
                report['actions'].append('lyric_fixed')
            if not options.get('dry_run'):
                tags.write_lyric(audio, fmt, target_lyric)
                report['lyric'] = target_lyric
        elif not target_lyric:
            report['actions'].append('lyric_missing')

    # ---- 3. 本地封面内嵌 ----
    if options.get('embed_cover') and not report['has_cover']:
        cover_bytes, mime = tags.find_external_cover(path)
        if cover_bytes:
            if not options.get('dry_run'):
                tags.write_cover(audio, fmt, cover_bytes, mime)
            report['has_cover'] = True
            report['cover_mime'] = mime
            report['cover_size'] = len(cover_bytes)
            report['actions'].append('cover_from_file')

    # ---- 4. 在线兜底：仍缺词 / 缺封面时联网补全 ----
    if options.get('backup_fill'):
        need_lyric = not report['has_lyric']
        need_cover = not report['has_cover']
        if need_lyric or need_cover:
            fetched = PROVIDER.fetch(title, artist, want_lyric=need_lyric, want_cover=need_cover)
            if need_lyric and fetched['lyric']:
                if not options.get('dry_run'):
                    tags.write_lyric(audio, fmt, fetched['lyric'])
                report['has_lyric'] = True
                report['lyric'] = fetched['lyric']
                report['actions'].append('lyric_backup')
                report['backup_source'] = fetched['source']
                report['matched_name'] = fetched['matched_name']
                report['matched_artist'] = fetched['matched_artist']
            elif need_lyric:
                report['actions'].append('backup_failed')
            if need_cover and fetched['cover_bytes']:
                if not options.get('dry_run'):
                    tags.write_cover(audio, fmt, fetched['cover_bytes'], fetched['cover_mime'])
                report['has_cover'] = True
                report['cover_mime'] = fetched['cover_mime']
                report['cover_size'] = len(fetched['cover_bytes'])
                report['actions'].append('cover_backup')

    if not options.get('dry_run'):
        audio.save()

    # 重算问题标签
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


def _run_fix(paths, options):
    with STATE_LOCK:
        STATE['running'] = True
        STATE['done'] = 0
        STATE['total'] = len(paths)
        STATE['results'] = []
        STATE['current'] = ''
    for path in paths:
        with STATE_LOCK:
            STATE['current'] = path
        try:
            res = _process_one(path, options)
        except Exception:
            res = {'path': path, 'actions': ['failed'], 'error': traceback.format_exc(limit=3)}
        with STATE_LOCK:
            STATE['done'] += 1
            STATE['results'].append(res)
    with STATE_LOCK:
        STATE['running'] = False
        STATE['current'] = ''


@app.route('/api/fix', methods=['POST'])
def api_fix():
    body = request.get_json(silent=True) or {}
    paths = body.get('paths') or []
    options = body.get('options') or {}
    if not paths:
        return jsonify({'started': False, 'error': '未选择曲目'})
    threading.Thread(target=_run_fix, args=(paths, options), daemon=True).start()
    return jsonify({'started': True, 'total': len(paths)})


def _run_delete(paths, backup, folder):
    """后台批量删除：backup=True 移入回收站目录，否则物理删除。"""
    trash_dir = os.path.join(
        folder, '.song-keeper-trash', time.strftime('%Y%m%d-%H%M%S')) if backup else ''
    with STATE_LOCK:
        STATE['running'] = True
        STATE['done'] = 0
        STATE['total'] = len(paths)
        STATE['results'] = []
        STATE['current'] = ''
    for path in paths:
        with STATE_LOCK:
            STATE['current'] = path
        try:
            if not _within(folder, path):
                res = {'path': path, 'actions': ['failed'], 'error': '路径不在扫描目录内'}
            else:
                action, err = tags.delete_track(path, backup, trash_dir)
                res = {'path': path, 'actions': [action], 'error': err}
        except Exception:
            res = {'path': path, 'actions': ['failed'], 'error': traceback.format_exc(limit=3)}
        with STATE_LOCK:
            STATE['done'] += 1
            STATE['results'].append(res)
    with STATE_LOCK:
        STATE['running'] = False
        STATE['current'] = ''


@app.route('/api/delete', methods=['POST'])
def api_delete():
    body = request.get_json(silent=True) or {}
    paths = body.get('paths') or []
    folder = (body.get('folder') or '').strip()
    backup = bool(body.get('backup', True))
    if not paths:
        return jsonify({'started': False, 'error': '未选择曲目'})
    threading.Thread(target=_run_delete, args=(paths, backup, folder), daemon=True).start()
    return jsonify({'started': True, 'total': len(paths)})


@app.route('/api/progress')
def api_progress():
    with STATE_LOCK:
        return jsonify({
            'running': STATE['running'],
            'done': STATE['done'],
            'total': STATE['total'],
            'current': STATE['current'],
            'results': STATE['results'],
        })


@app.route('/api/pick-folder', methods=['POST'])
def api_pick_folder():
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes('-topmost', True)
        folder = filedialog.askdirectory()
        root.destroy()
        return jsonify({'folder': folder or ''})
    except Exception as e:
        return jsonify({'folder': '', 'error': str(e)})


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=PORT, debug=False, threaded=True)
