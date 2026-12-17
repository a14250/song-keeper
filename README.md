# Song Keeper · 歌曲优选 / 歌词封面修复

本地一体化工具：扫描文件夹内歌曲，**自动去重选优**，同时检查**歌词错误 / 缺失**与**封面缺失**，批量清洗内嵌歌词、内嵌封面；本地资源不足时走**在线兜底**按标题 + 艺人取回歌词与封面。界面遵循 Apple Design 规范。

- 仓库：`a14250/song-keeper`
- 运行环境：Python 3.10+，Windows / macOS / Linux 均可（EXE 冻结脚本面向 Windows）

## 功能

### 1. 去重选优
- 按归一化标题 + 艺人聚成重复组，自动忽略 `(Live) / 伴奏 / Remix / 翻唱 / 演唱会 / 官方版` 等版本标注差异。
- 组内按音质打分选出「最佳版本」：无损 > 高码率 > 低码率，码率 / 采样率 / 时长加权；其余标记为重复。

### 2. 歌词诊断与修复
- 换行被写成字面 `\n / \r / \t`（播放器整段挤在一起、残留反斜杠 n）→ 还原真实换行，保留 LRC 时间轴。
- 歌词被序列化成 Python list / tuple repr 包裹（`['...']`、内部换行转义成字面 `\n`）→ 剥除外层包裹并还原换行。
- `NULL / None / 暂无歌词` 等空占位识别；未内嵌歌词、纯文本（无时间轴）、空行重复过多分别标注。
- 判定歌词格式：**LRC 时间轴 / 纯文本 / 空 / 纯音乐**，统计时间轴行数与正文字数，列表与详情均展示时间轴状态。
- 纯音乐 / 器乐曲目单独标记，不强行写入无效文本。

### 3. 封面内嵌
- 曲目缺封面时，优先从同目录同名图片、`cover / folder / 封面 / album / front` 等常见文件名读取并内嵌。

### 4. 在线兜底补全
- 本地标签清洗、同目录 `.lrc` / 图片都无法补齐，或修复失败时，按「标题 + 艺人」检索在线音源，取回匹配曲目的 LRC 歌词与封面图写入标签。
- 检索失败 / 网络不通时标记为兜底失败，不覆盖已有标签。

### 5. 进度与交互
- 批量修复在后台线程执行，前端轮询进度；**顶部进度面板**实时显示进度条、`已处理/总数`、当前曲目。
- 扫描结果分两个分区：**问题歌曲**（仅含需处理曲目）与**全部曲目**（全量列表）；支持按标题 / 艺人 / 专辑搜索，按标题、艺人、码率、时长、大小、问题优先排序，以及按问题类型筛选。
- 完成后顶部汇总「成功 / 在线补全 / 失败」数量，并自动重新扫描刷新列表状态，无需滚动到列表底部查看结果。

### 标签格式覆盖

| 格式 | 歌词标签 | 封面标签 |
| --- | --- | --- |
| MP3 | ID3v2 `USLT` | `APIC` |
| FLAC | Vorbis 注释 `LYRICS` | `PICTURE` |
| M4A | iTunes `©lyr` | `covr` |
| OGG | Vorbis 注释 `LYRICS` | 原生不支持，保留外部图 |

支持音频：`.mp3 .flac .m4a .ogg .oga .opus .wma .ape .wav`（以 mutagen 可识别为准）。

## 上游来源与依赖

本工具不是从零实现，在线检索与本地标签处理分别复用了上游开源项目：

- **[musicdl](https://github.com/CharlesPikachu/musicdl)**（CharlesPikachu，PolyForm Noncommercial License 1.0.0）：复用其音源客户端按关键词检索曲目，取回 `SongInfo.lyric` 与 `SongInfo.cover_url`。
- **mutagen**：读取 / 写回音频标签、元数据与音质信息（GPL-2.0-or-later，动态调用其 API，未修改源码）。
- **Flask**：本地 Web 服务与接口（BSD-3-Clause）。
- **requests**：下载在线封面图（Apache-2.0）。

完整第三方声明见 [`THIRD_PARTY_NOTICES.md`](./THIRD_PARTY_NOTICES.md)。

## 相对基础播放器的改动 / 优化清单

1. **去重分组与优选**：新增标题 / 艺人归一化、版本标注忽略、相似度分组、音质打分与最佳版本标记；基础播放器无去重能力。
2. **歌词规范化与问题检测**：字面转义还原、list/tuple repr 包裹拆解、空占位识别、缺词 / 纯文本 / 空行重复 / 纯音乐分类标注；判定 LRC 时间轴 / 纯文本 / 空 / 纯音乐格式并统计时间轴行数，保留有效 LRC 时间轴。
3. **封面内嵌与外部图检索**：同目录同名图与常见封面文件名匹配，按容器格式写回对应封面标签。
4. **在线兜底补全**：本地不足时按标题 + 艺人检索在线补词补封面，带匹配打分、单首超时与失败标记。
5. **批量后台处理 + 进度轮询**：修复在后台线程执行，前端轮询 `/api/progress`，界面不被阻塞。
6. **顶部进度面板**：实时进度条、计数、当前曲目，完成汇总成功 / 在线补全 / 失败，并自动刷新列表状态。
7. **Apple Design 前端**：系统字体层级、毛玻璃工具栏、按压缩放反馈、临界阻尼动效、深浅色适配、`prefers-reduced-motion` 降级。
8. **多容器标签写回**：统一封装 MP3 / FLAC / M4A / OGG 的歌词与封面标签读写。
9. **诊断统计与列表**：扫描曲目、重复组、缺歌词、无时间轴、缺封面、需修复六类计数；问题歌曲 / 全部曲目双分区展示，支持搜索、多维度排序与按问题类型筛选，列表与详情展示歌词格式、时间轴状态、音质、时长与大小。

## 运行

### 源码直接运行
```bash
pip install -r requirements.txt
python app.py
# 浏览器打开 http://127.0.0.1:5175 （端口可用环境变量 PORT 覆盖）
```

### Windows 打包 EXE
前置：已安装 Python 3.10+。双击 **`打包Windows.bat`**，或命令行执行：
```bat
pip install -r requirements.txt pyinstaller
pyinstaller song-keeper.spec --noconfirm
```
产物为 `dist\歌曲优选.exe`（onefile 单体），双击即可运行。

## 目录结构

```
song-keeper/
├─ app.py          # Flask 路由：扫描 / 详情 / 批量修复 / 进度 / 目录选择
├─ tags.py         # mutagen 标签读写 + 音质信息
├─ lyric_norm.py   # 歌词规范化与问题检测
├─ dedup.py        # 归一化、去重分组、组内优选打分
├─ backup.py       # 在线兜底：检索并取回歌词 / 封面
├─ static/
│  ├─ index.html
│  ├─ app.js
│  └─ style.css
├─ song-keeper.spec # PyInstaller 冻结配置（onefile）
├─ 打包Windows.bat  # Windows 一键打包
├─ requirements.txt
├─ THIRD_PARTY_NOTICES.md
└─ selftest.py     # 去重分组 + 清洗 + 兜底桩自测
```

## 自测

```bash
export SK_TEST_MP3=/path/to/sample.mp3   # 提供一个可读取的样例 MP3
python selftest.py
```
覆盖：重复组判定、字面 `\n` 还原、兜底桩写入歌词与封面并落盘校验。未设置 SK_TEST_MP3 时自测用例跳过。

## 注意事项

- 批量修复直接写入音频标签，**建议先备份原文件**再处理。
- 在线兜底依赖音源检索质量；标题 / 艺人标签越完整，匹配越准。
- OGG 原生不支持内嵌封面，封面保留在外部图片文件中。
- 受上游 musicdl Noncommercial 条款约束，本仓库仅限非商业用途。

## 许可证与免责

本仓库代码版权归作者所有；因复用 PolyForm Noncommercial 许可的 musicdl，整体分发受该 Noncommercial 条款约束。软件按「现状」提供，不附带任何明示或默示担保，使用风险自负。
