# -*- coding: utf-8 -*-
"""合并工具自测：去重分组 + 本地歌词清洗 + 在线兜底桩写入。

样例 MP3 路径由环境变量 SK_TEST_MP3 提供；未设置时用例跳过（不影响主程序）。
"""

import os
import shutil
import tempfile

from mutagen.mp3 import MP3
from mutagen.id3 import USLT, TIT2, TPE1

import tags
import dedup
import app

SRC = os.environ.get('SK_TEST_MP3', '')
PNG = bytes.fromhex(
    '89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489'
    '0000000a49444154789c630001000000050001005f52440000000049454e44ae426082')

BAD_LYRIC = "She got a beautiful eye\\n但她不是我的 type\\n我却不知道怎么开口"


def inject_bad_lyric(path):
    a = MP3(path)
    if a.tags is None:
        a.add_tags()
    a.tags.add(USLT(encoding=3, lang='eng', desc='', text=BAD_LYRIC))
    a.save()


def strip_tags(path):
    """清除副本上已有的 USLT / APIC，确保是无词无封面的干净副本。"""
    a = MP3(path)
    if a.tags is None:
        return
    for frame_id in ('USLT', 'APIC'):
        for old in a.tags.getall(frame_id):
            a.tags.delall(old.FrameID)
    a.save()


def set_meta(path, title, artist):
    """为副本写入独立的标题 / 艺人标签，避免三首同源副本被当成重复。"""
    a = MP3(path)
    if a.tags is None:
        a.add_tags()
    a.tags.delall('TIT2')
    a.tags.add(TIT2(encoding=3, text=title))
    a.tags.delall('TPE1')
    a.tags.add(TPE1(encoding=3, text=artist))
    a.save()


def main():
    if not SRC or not os.path.isfile(SRC):
        print('跳过：未设置样例 MP3 环境变量 SK_TEST_MP3')
        return
    tmp = tempfile.mkdtemp()
    try:
        names = ['晴天 - 周杰伦.mp3', '晴天 (Live) - 周杰伦.mp3', '稻香 - 周杰伦.mp3']
        paths = [os.path.join(tmp, n) for n in names]
        for p in paths:
            shutil.copy(SRC, p)
            strip_tags(p)
        set_meta(paths[0], '晴天', '周杰伦')
        set_meta(paths[1], '晴天 (Live)', '周杰伦')
        set_meta(paths[2], '稻香', '周杰伦')
        inject_bad_lyric(paths[0])  # A 注入字面 \n 坏歌词

        # ---- 扫描 + 分组 ----
        raw = tags.scan_folder(tmp, recursive=True)
        tracks = [tags.inspect_track(x['path']) for x in raw]
        members, groups = dedup.group_tracks(tracks)

        a = next(t for t in members if t['filename'] == '晴天 - 周杰伦.mp3')
        b = next(t for t in members if t['filename'] == '晴天 (Live) - 周杰伦.mp3')
        c = next(t for t in members if t['filename'] == '稻香 - 周杰伦.mp3')

        print('--- 分组 ---')
        for g in groups:
            print(f"组{g['group_id']}: {g['title']} / {g['artist']}  成员 {g['size']}")

        assert (a['group_size'], b['group_size']) == (2, 2), 'A/B 应为重复组'
        assert c['group_size'] == 1, 'C 应独立'
        assert a['group_id'] == b['group_id'], 'A/B 同组'
        assert 'literal_escape' in a['issues'], 'A 应识别字面转义'
        print('✓ 去重分组正确：A/B 重复，C 独立')

        # ---- 本地清洗歌词 ----
        res = app._process_one(a['path'], {
            'fix_lyric': True, 'use_lrc': False, 'embed_cover': False, 'backup_fill': False,
        })
        assert '\\n' not in res['lyric'], '修复后不应残留字面 \\n'
        assert 'lyric_fixed' in res['actions']
        print('✓ 本地歌词清洗：字面 \\n 已还原为换行')

        # ---- 兜底桩：联网补全歌词 + 封面 ----
        def fake_fetch(title, artist, want_lyric=True, want_cover=True):
            return {
                'lyric': '[00:01.00]兜底补全的歌词\n[00:03.00]第二段',
                'cover_bytes': PNG, 'cover_mime': 'image/png',
                'source': '咪咕', 'matched_name': title, 'matched_artist': artist,
            }
        app.PROVIDER.fetch = fake_fetch

        for p in (b['path'], c['path']):
            r = app._process_one(p, {
                'fix_lyric': False, 'use_lrc': False,
                'embed_cover': True, 'backup_fill': True,
            })
            assert r['has_lyric'], '兜底后应有歌词'
            assert r['has_cover'], '兜底后应有封面'
            assert 'lyric_backup' in r['actions']
            assert 'cover_backup' in r['actions']

        # 回读校验落盘
        rb = MP3(b['path'])
        uslt = rb.tags.getall('USLT')
        assert uslt and '兜底补全' in str(uslt[0].text)
        apic = rb.tags.getall('APIC')
        assert apic and len(apic[0].data) == len(PNG)
        print('✓ 兜底桩：歌词与封面均已写入并落盘')

        print('\nALL OK')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
