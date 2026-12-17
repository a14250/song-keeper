# -*- coding: utf-8 -*-
"""联网兜底补全歌词 / 封面。

本地标签清洗、同目录 .lrc / 图片都无法补齐时，按「标题 + 艺人」走 musicdl
检索，取回匹配曲目的带时间轴 LRC 歌词与封面图，交回写回标签。检索失败 / 网络
不通时返回空结果，由上层标记为兜底失败，不污染已有标签。

四源（咪咕 / 网易云 / 酷我 / QQ）逐源隔离：单源网络挂起只阻塞限时窗口，超时即
跳过该源，不拖垮整首；歌词 / 封面跨候选互补，优先标题与艺人一致的曲目。
"""

import re
import difflib
import threading
import time

import requests

from dedup import norm_text
import lyric_norm

# 国内音源，按顺序自动切换兜底；只用于在线检索歌词与封面，不下载音频。
DEFAULT_SOURCES = [
    'MiguMusicClient', 'NeteaseMusicClient', 'KuwoMusicClient', 'QQMusicClient',
    'KugouMusicClient', 'QianqianMusicClient', 'FiveSingMusicClient', 'JooxMusicClient',
]
SOURCE_LABEL = {
    'MiguMusicClient': '咪咕', 'NeteaseMusicClient': '网易云',
    'KuwoMusicClient': '酷我', 'QQMusicClient': 'QQ音乐',
    'KugouMusicClient': '酷狗', 'QianqianMusicClient': '千千',
    'FiveSingMusicClient': '五sing', 'JooxMusicClient': 'JOOX',
}
SEARCH_SIZE = 4
SOURCE_TIMEOUT = 7
COVER_TIMEOUT = 10
HTTP_TIMEOUT = (5, 10)

_UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
       '(KHTML, like Gecko) Chrome/124.0 Safari/537.36')

_TS_LINE = re.compile(r'^\s*\[\d{1,2}:\d{2}[.:]\d{1,2}\]')
_META_LINE = re.compile(
    r'^\s*\[\s*(ti|ar|al|by|offset|ver|kuwo|ml|re|length|total|hash|id|qmusic|qqmusic)\s*:',
    re.I)
_INSTRUMENTAL_HINT = re.compile(r'纯音乐|伴奏|instrumental|karaoke|伴奏版', re.I)


def _title_match(a: str, b: str) -> bool:
    na, nb = norm_text(a), norm_text(b)
    if not na or not nb:
        return False
    if na == nb or na in nb or nb in na:
        return True
    return difflib.SequenceMatcher(None, na, nb).ratio() >= 0.8


class _NullProgress:
    def add_task(self, *a, **k): return 0
    def update(self, *a, **k): pass
    def advance(self, *a, **k): pass
    def __getattr__(self, _): return lambda *a, **k: None


def _clean_lrc(lyric: str) -> str:
    if not lyric:
        return ''
    out = []
    for ln in lyric.splitlines():
        s = ln.strip()
        if not s:
            continue
        if _TS_LINE.match(s) or not _META_LINE.match(s):
            out.append(s)
    return '\n'.join(out)


def _is_instrumental(lyric: str) -> bool:
    if not lyric:
        return True
    if _INSTRUMENTAL_HINT.search(lyric):
        return True
    return lyric_norm.is_instrumental(lyric)


def _sniff_image(data: bytes):
    if not data or len(data) < 12:
        return None, False
    head = data[:16]
    if head[:3] == b'\xff\xd8\xff':
        return 'image/jpeg', True
    if head[:8] == b'\x89PNG\r\n\x1a\n':
        return 'image/png', True
    if head[:6] in (b'GIF87a', b'GIF89a'):
        return 'image/gif', True
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'image/webp', True
    if head[:4] == b'ftyp' and (b'avif' in head or b'avis' in head):
        return 'image/avif', True
    if head.lstrip()[:1] in (b'<', b'{'):
        return None, False
    return None, False


class FallbackProvider:
    """懒加载 musicdl 客户端，逐源隔离检索。"""

    def __init__(self, sources=None):
        self._lock = threading.Lock()
        self._mc = None
        self._sources = sources or DEFAULT_SOURCES

    def _build(self):
        from musicdl import musicdl
        cfg = {s: {'search_size_per_source': SEARCH_SIZE, 'disable_print': True}
               for s in self._sources}
        mc = musicdl.MusicClient(music_sources=self._sources,
                                 init_music_clients_cfg=cfg)
        for client in mc.music_clients.values():
            self._patch(client)
        return mc

    @staticmethod
    def _patch(client):
        client.maintain_session = True
        session = client.session
        orig_get, orig_post = session.get, session.post

        def _get(url, **kwargs):
            kwargs.setdefault('timeout', HTTP_TIMEOUT)
            return orig_get(url, **kwargs)

        def _post(url, **kwargs):
            kwargs.setdefault('timeout', HTTP_TIMEOUT)
            return orig_post(url, **kwargs)

        session.get, session.post = _get, _post

    def _client(self, source):
        with self._lock:
            if self._mc is None:
                self._mc = self._build()
        return self._mc.music_clients.get(source)

    def _search(self, keyword: str, cancel_event=None):
        boxes = [{} for _ in self._sources]
        threads = []

        def run(src, sink):
            try:
                client = self._client(src)
                if client is None:
                    return
                urls = client._constructsearchurls(
                    keyword=keyword, rule={}, request_overrides={})
                collected = sink.setdefault('infos', [])
                for url in urls:
                    if cancel_event is not None and cancel_event.is_set():
                        return
                    client._search(keyword=keyword, search_url=url,
                                   request_overrides={},
                                   song_infos=collected,
                                   progress=_NullProgress())
            except Exception as e:
                sink['error'] = f"{type(e).__name__}: {str(e)[:160]}"
                return

        for source, box in zip(self._sources, boxes):
            t = threading.Thread(target=run, args=(source, box), daemon=True)
            t.start()
            threads.append(t)

        deadline = time.time() + SOURCE_TIMEOUT
        for t in threads:
            t.join(max(0.1, deadline - time.time()))

        infos = []
        for box in boxes:
            if box.get('infos'):
                infos.extend(box['infos'])
        errors = [b.get('error') for b in boxes if b.get('error')]
        return infos, errors

    def _score(self, si, target_title: str, target_artist: str) -> int:
        """匹配分：歌名优先——歌名一致得分最高，其次艺人；纯音乐占位扣分。"""
        name = str(getattr(si, 'song_name', '') or '')
        singer = str(getattr(si, 'singers', '') or '')
        score = 0
        na, nb, ns = norm_text(name), norm_text(target_title), norm_text(singer)
        if na == nb:
            score += 5
        elif na and nb and (na in nb or nb in na):
            score += 2
        elif difflib.SequenceMatcher(None, na, nb).ratio() >= 0.8:
            score += 1
        if ns and norm_text(target_artist) and ns == norm_text(target_artist):
            score += 2
        elif target_artist and ns and ns in norm_text(target_artist):
            score += 1
        lyric = str(getattr(si, 'lyric', '') or '')
        if _is_instrumental(lyric):
            score -= 3
        elif lyric_norm.has_timestamp(lyric):
            score += 1
        return score

    def _fetch_cover(self, cover_url: str, headers=None):
        if not cover_url:
            return None, '', '无封面地址'
        hdrs = {'User-Agent': _UA, 'Accept': 'image/*,*/*;q=0.8'}
        if headers:
            hdrs.update(headers)
        last = ''
        for _ in range(2):
            try:
                resp = requests.get(cover_url, headers=hdrs, timeout=COVER_TIMEOUT,
                                     allow_redirects=True)
                if resp.status_code != 200:
                    last = f'HTTP {resp.status_code}'
                    continue
                data = resp.content
                mime, ok = _sniff_image(data)
                if not ok:
                    last = '封面非图片（防盗链/错误页）'
                    continue
                return data, mime, ''
            except requests.RequestException as e:
                last = f'网络异常：{type(e).__name__}'
            except Exception as e:
                last = f'解析异常：{type(e).__name__}'
        return None, '', last

    @staticmethod
    def _pick_lyric(infos: list, title: str, artist: str, need_timeline: bool) -> str:
        provider = FallbackProvider()
        best = None
        for si in infos:
            if not _title_match(getattr(si, 'song_name', '') or '', title):
                continue
            lyric = str(getattr(si, 'lyric', '') or '')
            if not lyric or _is_instrumental(lyric):
                continue
            if need_timeline and not lyric_norm.has_timestamp(lyric):
                continue
            score = provider._score(si, title, artist)
            if best is None or score > best[0]:
                best = (score, _clean_lrc(lyric))
        return best[1] if best else ''

    def fetch(self, title: str, artist: str, want_lyric=True, want_cover=True,
              need_timeline=False, cancel_event=None) -> dict:
        result = {'lyric': '', 'cover_bytes': None, 'cover_mime': '',
                  'source': '', 'matched_name': '', 'matched_artist': '',
                  'cover_fail': '', 'search_fail': '', 'cover_url': ''}
        keyword = f"{title} {artist}".strip()
        if not keyword or not title:
            return result

        infos, errors = self._search(keyword, cancel_event)
        if errors:
            result['search_fail'] = errors[0]
        if not infos or (cancel_event is not None and cancel_event.is_set()):
            return result

        infos.sort(key=lambda si: self._score(si, title, artist), reverse=True)
        si = infos[0]

        result['matched_name'] = str(getattr(si, 'song_name', '') or '')
        result['matched_artist'] = str(getattr(si, 'singers', '') or '')
        result['source'] = SOURCE_LABEL.get(getattr(si, 'source', ''), '在线')

        if want_lyric:
            result['lyric'] = self._pick_lyric(infos, title, artist, need_timeline)

        if want_cover:
            last_reason = ''
            last_url = ''
            cover_url_ok = ''
            for cand in infos:
                if cancel_event is not None and cancel_event.is_set():
                    break
                cover_url = str(getattr(cand, 'cover_url', '') or '')
                if not cover_url:
                    continue
                last_url = cover_url
                headers = dict(getattr(cand, 'default_download_headers', {}) or {})
                data, mime, reason = self._fetch_cover(cover_url, headers)
                if data:
                    result['cover_bytes'], result['cover_mime'] = data, mime
                    cover_url_ok = cover_url
                    break
                last_reason = reason
            result['cover_fail'] = last_reason
            result['cover_url'] = cover_url_ok or last_url

        return result


PROVIDER = FallbackProvider()
