# -*- coding: utf-8 -*-
"""音频标签读写封装（mutagen）。

支持 MP3 / FLAC / OGG / M4A 等常见容器，统一读取 / 写回歌词、封面、
标题、艺人、专辑，并读取音质信息（码率 / 采样率 / 时长 / 是否无损）。
"""

import os
import re
import shutil
import time

from mutagen.mp3 import MP3
from mutagen.id3 import USLT, APIC
from mutagen.flac import FLAC, Picture
from mutagen.oggvorbis import OggVorbis
from mutagen.mp4 import MP4, MP4Cover

import lyric_norm

AUDIO_EXTS = {'.mp3', '.flac', '.m4a', '.ogg', '.oga', '.opus', '.wma', '.ape', '.wav'}
COVER_IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp'}

# 删除备份的回收站目录（扫描时跳过，避免被移走的曲目重新出现）
TRASH_DIR_NAME = '.song-keeper-trash'
SKIP_DIRS = {TRASH_DIR_NAME}

# 同目录常见封面文件名（去扩展名小写匹配）
COVER_FILENAMES = {'cover', 'folder', '封面', 'album', 'front', 'folder.png'}


# ---------------------------------------------------------------------------
# 扫描
# ---------------------------------------------------------------------------

def scan_folder(folder: str, recursive: bool = True) -> list:
    tracks = []
    if not folder or not os.path.isdir(folder):
        return tracks
    walker = os.walk(folder) if recursive else [(folder, os.listdir(folder), [])]
    for root, dirs, files in walker:
        # 跳过回收站目录与隐藏目录，避免被删曲目重新出现
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith('.')]
        for name in files:
            ext = os.path.splitext(name)[1].lower()
            if ext in AUDIO_EXTS:
                tracks.append({
                    'path': os.path.join(root, name),
                    'filename': name,
                    'ext': ext,
                })
    tracks.sort(key=lambda t: t['filename'].lower())
    return tracks


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------

def _open_audio(path: str):
    ext = os.path.splitext(path)[1].lower()
    if ext == '.mp3':
        return MP3(path), 'mp3'
    if ext == '.flac':
        return FLAC(path), 'flac'
    if ext in ('.ogg', '.oga'):
        return OggVorbis(path), 'ogg'
    if ext == '.m4a':
        return MP4(path), 'm4a'
    from mutagen import File as MutagenFile
    audio = MutagenFile(path)
    return audio, 'other'


def _first(values):
    if not values:
        return ''
    v = values[0]
    return '' if v is None else str(v)


def _split_filename(stem: str) -> tuple:
    """从文件名（去扩展名）解析标题 / 艺人。

    常见命名：`标题 - 艺人`、`标题 - 艺人 - 专辑`；拆不开时整串作为标题。
    """
    parts = [p.strip() for p in re.split(r'\s[-–—]\s', stem) if p.strip()]
    if len(parts) >= 2:
        return parts[0], parts[1]
    return stem.strip(), ''


def read_lyric(audio, fmt: str) -> str:
    """返回原始内嵌歌词字符串（可能含字面转义 / 占位）。"""
    if fmt == 'mp3':
        tags = audio.tags
        if tags is None:
            return ''
        for uslt in tags.getall('USLT'):
            text = getattr(uslt, 'text', '') or ''
            if str(text).strip():
                return str(text)
        return ''
    if fmt == 'flac':
        return _first(audio.get('LYRICS'))
    if fmt == 'ogg':
        return _first(audio.get('LYRICS'))
    if fmt == 'm4a':
        return _first(audio.get('\xa9lyr'))
    for key in ('LYRICS', 'lyrics', '\xa9lyr'):
        if key in audio:
            return _first(audio[key])
    return ''


def read_cover(audio, fmt: str):
    """返回 (cover_bytes, mime)；无封面返回 (None, '')。"""
    if fmt == 'mp3':
        tags = audio.tags
        if tags is None:
            return None, ''
        for apic in tags.getall('APIC'):
            if apic.data:
                return bytes(apic.data), (apic.mime or 'image/jpeg')
        return None, ''
    if fmt == 'flac':
        pics = audio.pictures
        if pics:
            p = pics[0]
            return bytes(p.data), (p.mime or 'image/jpeg')
        return None, ''
    if fmt == 'ogg':
        return None, ''
    if fmt == 'm4a':
        covr = audio.get('covr') or []
        if covr:
            data = bytes(covr[0])
            fmt_enc = covr[0].imageformat
            mime = 'image/png' if fmt_enc == MP4Cover.FORMAT_PNG else 'image/jpeg'
            return data, mime
        return None, ''
    return None, ''


def read_meta(audio, fmt: str) -> dict:
    if fmt == 'mp3':
        tags = audio.tags or {}
        return {
            'title': _first(tags.getall('TIT2')) if hasattr(tags, 'getall') else '',
            'artist': _first(tags.getall('TPE1')) if hasattr(tags, 'getall') else '',
            'album': _first(tags.getall('TALB')) if hasattr(tags, 'getall') else '',
        }
    if fmt == 'm4a':
        return {
            'title': _first(audio.get('\xa9nam')),
            'artist': _first(audio.get('\xa9ART')),
            'album': _first(audio.get('\xa9alb')),
        }
    return {
        'title': _first(audio.get('TITLE')),
        'artist': _first(audio.get('ARTIST')),
        'album': _first(audio.get('ALBUM')),
    }


def read_quality(audio, ext: str) -> dict:
    info = getattr(audio, 'info', None)
    bitrate = getattr(info, 'bitrate', 0) or 0
    sample_rate = getattr(info, 'sample_rate', 0) or 0
    length = getattr(info, 'length', 0) or 0
    if bitrate:
        bitrate = int(bitrate / 1000)  # kbps
    lossless = ext in ('.flac', '.wav', '.ape')
    return {
        'duration': round(float(length), 1) if length else 0,
        'bitrate': bitrate,
        'sample_rate': sample_rate,
        'lossless': lossless,
    }


def quality_score(audio, ext: str) -> int:
    """组内优选打分：无损 > 高码率 > 低码率，采样率 / 时长为辅。"""
    q = read_quality(audio, ext)
    score = 0
    score += q['bitrate']
    score += q['sample_rate'] / 1000
    score += q['duration'] / 10
    if q['lossless']:
        score += 320  # 无损保底加权
    return int(score)


def inspect_track(path: str) -> dict:
    """读取单首曲目并生成分析报告（不写盘）。"""
    report = {'path': path, 'filename': os.path.basename(path)}
    try:
        report['size'] = os.path.getsize(path)
    except OSError:
        report['size'] = 0
    try:
        audio, fmt = _open_audio(path)
        ext = os.path.splitext(path)[1].lower()
        report['format'] = fmt
        raw_lyric = read_lyric(audio, fmt)
        normalized = lyric_norm.normalize_lyric(raw_lyric)
        issues = lyric_norm.detect_issues(raw_lyric, normalized)
        cover_bytes, cover_mime = read_cover(audio, fmt)
        meta = read_meta(audio, fmt)
        quality = read_quality(audio, ext)
        fb_title, fb_artist = _split_filename(os.path.splitext(report['filename'])[0])

        report.update({
            'title': meta['title'] or fb_title,
            'artist': meta['artist'] or fb_artist,
            'album': meta['album'],
            'raw_lyric': raw_lyric,
            'lyric': normalized,
            'issues': issues,
            'issue_labels': [lyric_norm.describe_issue(i) for i in issues],
            'has_lyric': bool(normalized),
            'has_timestamp': lyric_norm.has_timestamp(normalized),
            'lyric_format': lyric_norm.lyric_format(normalized),
            'time_lines': lyric_norm.count_timestamp_lines(normalized),
            'line_count': len([ln for ln in normalized.split('\n') if ln.strip()]),
            'has_cover': bool(cover_bytes),
            'cover_mime': cover_mime,
            'cover_size': len(cover_bytes) if cover_bytes else 0,
            **quality,
            'ok': not (lyric_norm.FIXABLE_ISSUES & set(issues)),
        })
    except Exception as exc:
        report.update({
            'format': 'unknown', 'issues': ['read_error'],
            'issue_labels': [f'读取失败：{exc.__class__.__name__}'],
            'raw_lyric': '', 'lyric': '', 'has_lyric': False,
            'has_timestamp': False, 'lyric_format': 'empty',
            'time_lines': 0, 'line_count': 0,
            'has_cover': False, 'cover_mime': '', 'cover_size': 0,
            'duration': 0, 'bitrate': 0, 'sample_rate': 0, 'lossless': False,
            'size': 0, 'error': str(exc), 'ok': False,
        })
    return report


# ---------------------------------------------------------------------------
# 外部资源（同目录 .lrc / 封面图）
# ---------------------------------------------------------------------------

def _read_lrc_file(lrc_path: str) -> str:
    for enc in ('utf-8', 'utf-8-sig', 'gb18030', 'gbk'):
        try:
            with open(lrc_path, 'r', encoding=enc) as fp:
                return fp.read()
        except (UnicodeDecodeError, OSError):
            continue
    return ''


def find_external_lrc(audio_path: str) -> str:
    """同目录同名 .lrc；返回规范化后的歌词，找不到返回 ''。"""
    base = os.path.splitext(audio_path)[0]
    for ext in ('.lrc', '.LRC'):
        candidate = base + ext
        if os.path.isfile(candidate):
            return lyric_norm.normalize_lyric(_read_lrc_file(candidate))
    return ''


def find_external_cover(audio_path: str):
    """同目录封面图：优先同名图片，其次常见封面文件名。返回 (bytes, mime)。"""
    base_dir = os.path.dirname(audio_path)
    base = os.path.splitext(os.path.basename(audio_path))[0]
    candidates = []
    for ext in COVER_IMAGE_EXTS:
        candidates.append(os.path.join(base_dir, base + ext))
    for name in COVER_FILENAMES:
        for ext in COVER_IMAGE_EXTS:
            candidates.append(os.path.join(base_dir, name + ext))
    for candidate in candidates:
        if os.path.isfile(candidate):
            ext = os.path.splitext(candidate)[1].lower()
            mime = 'image/png' if ext == '.png' else 'image/jpeg'
            try:
                with open(candidate, 'rb') as fp:
                    return fp.read(), mime
            except OSError:
                continue
    return None, ''


# ---------------------------------------------------------------------------
# 写回
# ---------------------------------------------------------------------------

def _ensure_mp3_tags(audio):
    if audio.tags is None:
        audio.add_tags()
    return audio.tags


def write_lyric(audio, fmt: str, lyric: str):
    lyric = lyric_norm.normalize_lyric(lyric)
    if fmt == 'mp3':
        tags = _ensure_mp3_tags(audio)
        for old in tags.getall('USLT'):
            tags.delall(old.FrameID)
        tags.add(USLT(encoding=3, lang='eng', desc='', text=lyric))
    elif fmt == 'flac':
        audio['LYRICS'] = [lyric]
    elif fmt == 'ogg':
        audio['LYRICS'] = [lyric]
    elif fmt == 'm4a':
        audio['\xa9lyr'] = [lyric]
    else:
        audio['LYRICS'] = [lyric]


def write_cover(audio, fmt: str, data: bytes, mime: str):
    if not data:
        return
    if fmt == 'mp3':
        tags = _ensure_mp3_tags(audio)
        for old in tags.getall('APIC'):
            tags.delall(old.FrameID)
        tags.add(APIC(encoding=3, mime=mime, type=3, desc='', data=data))
    elif fmt == 'flac':
        audio.clear_pictures()
        audio.add_picture(Picture(type=3, mime=mime, desc='', data=data))
    elif fmt == 'm4a':
        audio['covr'] = [MP4Cover(data, imageformat=(
            MP4Cover.FORMAT_PNG if mime == 'image/png' else MP4Cover.FORMAT_JPEG))]
    elif fmt == 'ogg':
        pass  # Vorbis 原生不内嵌封面


# ---------------------------------------------------------------------------
# 删除（备份到回收站目录 / 物理删除）
# ---------------------------------------------------------------------------

def _unique_dest(dest: str) -> str:
    """同名文件追加 `~序号` 后缀，避免覆盖。"""
    if not os.path.exists(dest):
        return dest
    base, ext = os.path.splitext(dest)
    i = 1
    while True:
        candidate = f"{base}~{i}{ext}"
        if not os.path.exists(candidate):
            return candidate
        i += 1


def delete_track(path: str, backup: bool, trash_dir: str):
    """删除单首曲目。

    - backup=True：移动到 ``trash_dir``（回收站目录，可恢复）；
    - backup=False：物理删除。
    返回 ``(action, error)``，action ∈ trashed / deleted / failed / missing。
    """
    if not os.path.isfile(path):
        return 'missing', '文件不存在'
    try:
        if backup:
            os.makedirs(trash_dir, exist_ok=True)
            dest = _unique_dest(os.path.join(trash_dir, os.path.basename(path)))
            shutil.move(path, dest)
            return 'trashed', ''
        os.remove(path)
        return 'deleted', ''
    except OSError as exc:
        return 'failed', str(exc)
