# -*- coding: utf-8 -*-
"""歌词规范化与问题检测。

负责把内嵌标签里常见的错误歌词还原成可用文本：
- 字面转义的 \\r\\n / \\n / \\r / \\t 还原为真实换行 / 空格；
- 清理 NULL / None / 暂无歌词 等占位；
- 折叠连续空行；
- 识别「纯音乐 / 器乐曲目」占位（无人声歌词，属正常）。
"""

import re

# 归一化后命中即视为空占位（不区分大小写）
EMPTY_TOKENS = {'', 'NULL', 'NONE', 'NAN', '暂无歌词', '暂无歌词。', '无歌词'}
# 纯音乐 / 器乐占位：保留，但单独标记，避免误判为损坏
INSTRUMENTAL_PATTERNS = (
    re.compile(r'纯音乐[，,]?请欣赏'),
    re.compile(r'^纯音乐$'),
)

_TIME_LINE = re.compile(r'^\s*\[\d{1,2}:\d{2}(?:[.:]\d{1,3})?\]')


def _strip_literal_escapes(text: str) -> str:
    """把字面两字符转义还原为真实字符，不影响 LRC 时间戳。"""
    if text is None:
        return ''
    s = str(text)
    # 顺序很重要：先处理组合 \r\n，再单独的 \r / \n / \t
    s = s.replace('\\r\\n', '\n').replace('\\r', '\r').replace('\\n', '\n').replace('\\t', ' ')
    return s


def normalize_lyric(text) -> str:
    """返回清洗后的歌词文本；无法识别的占位返回 ''。"""
    if text is None:
        return ''
    s = _strip_literal_escapes(text)
    # 折叠 2 个及以上连续换行为 1 个
    s = re.sub(r'\n{2,}', '\n', s)
    s = '\n'.join(line.strip() for line in s.split('\n'))
    s = s.strip()
    if s.upper() in EMPTY_TOKENS:
        return ''
    return s


def is_instrumental(lyric: str) -> bool:
    """判断清洗后的歌词是否为纯音乐 / 器乐占位。"""
    if not lyric:
        return False
    return any(p.search(lyric) for p in INSTRUMENTAL_PATTERNS)


def has_timestamp(lyric: str) -> bool:
    """是否含 LRC 时间戳行。"""
    if not lyric:
        return False
    return any(_TIME_LINE.match(line) for line in lyric.split('\n'))


def detect_issues(raw, normalized: str) -> list:
    """根据原始内嵌歌词与清洗结果，返回问题标签列表。

    标签：
    - literal_escape  仍含字面转义 \n 等（清洗前）
    - placeholder     归一化后为空占位
    - no_lyric        无歌词字段 / 空
    - instrumental    纯音乐占位（提示，非损坏）
    - plain_text      有词但无时间戳
    - blank_heavy     连续空行过多
    """
    issues = []
    raw_s = '' if raw is None else str(raw)

    if not raw_s.strip():
        issues.append('no_lyric')
        return issues

    if ('\\n' in raw_s) or ('\\r' in raw_s) or ('\\t' in raw_s):
        issues.append('literal_escape')

    if not normalized:
        issues.append('placeholder')
        return issues

    if is_instrumental(normalized):
        issues.append('instrumental')

    if not has_timestamp(normalized):
        issues.append('plain_text')

    if re.search(r'\n{2,}', raw_s):
        issues.append('blank_heavy')

    return issues


def describe_issue(issue: str) -> str:
    return {
        'literal_escape': '换行被写成字面 \n',
        'placeholder': '歌词为占位空词',
        'no_lyric': '未内嵌歌词',
        'instrumental': '纯音乐 / 器乐曲目',
        'plain_text': '纯文本歌词（无时间轴）',
        'blank_heavy': '空行重复过多',
    }.get(issue, issue)
