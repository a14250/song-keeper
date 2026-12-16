# 第三方与上游声明（Third-Party Notices）

本仓库的「在线兜底补全」能力复用了开源项目 **musicdl** 的音源检索能力。

## musicdl

- 版权：Copyright (c) 2018–2026 CharlesPikachu
- 上游仓库：https://github.com/CharlesPikachu/musicdl
- 许可证：**PolyForm Noncommercial License 1.0.0**
- 许可证全文：https://polyformproject.org/licenses/noncommercial/1.0.0
- 本工具复用点：按「标题 + 艺人」调用 musicdl 各音源客户端检索曲目，取回匹配曲目的歌词（`SongInfo.lyric`）与封面地址（`SongInfo.cover_url`），再由本工具写入本地音频标签。

> 依据上游 Noncommercial 条款，本仓库同样仅限非商业用途（个人研究、学习、私人娱乐、爱好项目等）。如用于商业场景，请先取得上游权利人授权。

## 其他依赖

| 依赖 | 用途 | 许可证 |
| --- | --- | --- |
| Flask | 本地 Web 服务与接口 | BSD-3-Clause |
| mutagen | 读取 / 写回音频标签（歌词、封面、元数据、音质） | GPL-2.0-or-later |
| requests | 下载在线封面图 | Apache-2.0 |

> mutagen 为 GPL-2.0-or-later；本工具以动态调用其 Python API 的方式使用，未修改 mutagen 源码。
