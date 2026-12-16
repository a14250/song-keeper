# -*- coding: utf-8 -*-
"""联网兜底补全歌词 / 封面。

本地标签清洗、同目录 .lrc / 图片都无法补齐时，按「标题 + 艺人」走 musicdl
检索，取回匹配曲目的 LRC 歌词与封面图，交回写回标签。检索失败 / 网络不通
时返回空结果，由上层标记为兜底失败，不污染已有标签。
"""

import threading

import requests

from dedup import norm_text

DEFAULT_SOURCES = ['MiguMusicClient']
SOURCE_LABEL = {
    'MiguMusicClient': '咪咕', 'NeteaseMusicClient': '网易云',
    'KuwoMusicClient': '酷我', 'QQMusicClient': 'QQ音乐',
}
SEARCH_SIZE = 4
PER_TRACK_TIMEOUT = 15  # 单首兜底检索上限（秒）
COVER_TIMEOUT = 10

_UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
       '(KHTML, like Gecko) Chrome/124.0 Safari/537.36')


class _NullProgress:
    def add_task(self, *a, **k): return 0
    def update(self, *a, **k): pass
    def advance(self, *a, **k): pass
    def __getattr__(self, _): return lambda *a, **k: None


class FallbackProvider:
    """懒加载 musicdl 客户端，线程内串行检索。"""

    def __init__(self, sources=None):
        self._lock = threading.Lock()
        self._mc = None
        self._sources = sources or DEFAULT_SOURCES

    def _build(self):
        from musicdl import musicdl
        cfg = {s: {'search_size_per_source': SEARCH_SIZE, 'disable_print': True}
               for s in self._sources}
        return musicdl.MusicClient(music_sources=self._sources,
                                   init_music_clients_cfg=cfg)

    def _client(self, source):
        with self._lock:
            if self._mc is None:
                self._mc = self._build()
        return self._mc.music_clients[source]

    def _search(self, keyword: str) -> list:
        infos = []
        for source in self._sources:
            try:
                client = self._client(source)
                urls = client._constructsearchurls(keyword=keyword, rule={}, request_overrides={})
                for url in urls:
                    client._search(keyword=keyword, search_url=url, request_overrides={},
                                   song_infos=infos, progress=_NullProgress())
            except Exception:
                continue
        return infos

    def _score(self, si, target_title: str, target_artist: str) -> int:
        """匹配分：标题 / 艺人归一化相等得分最高。"""
        name = str(getattr(si, 'song_name', '') or '')
        singer = str(getattr(si, 'singers', '') or '')
        score = 0
        if norm_text(name) == norm_text(target_title):
            score += 2
        if norm_text(singer) == norm_text(target_artist):
            score += 2
        elif target_artist and norm_text(singer) and norm_text(singer) in norm_text(target_artist):
            score += 1
        if getattr(si, 'lyric', None):
            score += 1
        return score

    def _fetch_cover(self, cover_url: str, headers=None):
        if not cover_url:
            return None, ''
        hdrs = {'User-Agent': _UA}
        if headers:
            hdrs.update(headers)
        try:
            resp = requests.get(cover_url, headers=hdrs, timeout=COVER_TIMEOUT)
            resp.raise_for_status()
            ctype = resp.headers.get('Content-Type', 'image/jpeg').lower()
            mime = 'image/png' if 'png' in ctype else 'image/jpeg'
            return resp.content, mime
        except Exception:
            return None, ''

    def fetch(self, title: str, artist: str, want_lyric=True, want_cover=True) -> dict:
        """返回 {'lyric','cover_bytes','cover_mime','source','matched_name','matched_artist'}。

        取不到的字段给空值。整体失败时 lyric='' 且 cover_bytes=None。
        """
        result = {'lyric': '', 'cover_bytes': None, 'cover_mime': '',
                  'source': '', 'matched_name': '', 'matched_artist': ''}
        keyword = f"{title} {artist}".strip()
        if not keyword or not title:
            return result

        box = {}
        err = {}

        def work():
            try:
                box['infos'] = self._search(keyword)
            except Exception as e:
                err['e'] = e

        t = threading.Thread(target=work, daemon=True)
        t.start()
        t.join(PER_TRACK_TIMEOUT)
        if t.is_alive() or err.get('e') or not box.get('infos'):
            return result

        infos = box['infos']
        infos.sort(key=lambda si: self._score(si, title, artist), reverse=True)
        si = infos[0]

        result['matched_name'] = str(getattr(si, 'song_name', '') or '')
        result['matched_artist'] = str(getattr(si, 'singers', '') or '')
        result['source'] = SOURCE_LABEL.get(getattr(si, 'source', ''), '在线')

        if want_lyric:
            result['lyric'] = str(getattr(si, 'lyric', '') or '')

        if want_cover:
            headers = dict(getattr(si, 'default_download_headers', {}) or {})
            data, mime = self._fetch_cover(str(getattr(si, 'cover_url', '') or ''), headers)
            result['cover_bytes'], result['cover_mime'] = data, mime

        return result


# 全局单例
PROVIDER = FallbackProvider()
