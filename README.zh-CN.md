<div align="center">

<img src="assets/logo.svg" width="140" alt="Sloppy Player logo">

# Sloppy Player

**Roblox [Desert Bus](https://www.roblox.com/games/14662419251/Desert-Bus) 和[雪天](https://www.roblox.com/games/117061191865242)吉他自动演奏器，支持 MIDI 和 MusicXML 乐谱。**
按吉他的六根弦编配，以毫秒级的时间精度演奏。

[![Release](https://img.shields.io/github/v/release/Akureyri-i/sloppy-player?style=flat-square&color=4a4ed3)](https://github.com/Akureyri-i/sloppy-player/releases)
[![Downloads](https://img.shields.io/github/downloads/Akureyri-i/sloppy-player/total?style=flat-square&color=4a4ed3)](https://github.com/Akureyri-i/sloppy-player/releases)
[![Stars](https://img.shields.io/github/stars/Akureyri-i/sloppy-player?style=flat-square&color=4a4ed3)](https://github.com/Akureyri-i/sloppy-player/stargazers)
[![License](https://img.shields.io/github/license/Akureyri-i/sloppy-player?style=flat-square&color=4a4ed3)](LICENSE)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-4a4ed3?style=flat-square)
![Vibe coded](https://img.shields.io/badge/vibe-coded-8d91f6?style=flat-square)

[![下载](https://img.shields.io/badge/下载-SloppyPlayer%201.2.0-4a4ed3?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/Akureyri-i/sloppy-player/releases/latest)
[![使用指南](https://img.shields.io/badge/使用指南-阅读-6f73ee?style=for-the-badge)](USER_GUIDE.zh-CN.md)
[![English](https://img.shields.io/badge/English-read-8d91f6?style=for-the-badge)](README.md)

</div>

> [!NOTE]
> **Sloppy Player 是一个 Vibe Coding 项目。** 全部代码由 AI 模型 GPT 6 Astra、Claude Opus 5.5 和 Claude Opus 5.6 编写。Akureyri 负责指导和做决定，没有编写代码。

<img src="assets/hero.zh-CN.png" alt="Sloppy Player 主窗口：Desert Bus 的音符视图和编配面板">

## 为 Desert Bus 和雪天而做

Sloppy Player 是为两款 Roblox 游戏里的吉他做的：[Desert Bus](https://www.roblox.com/games/14662419251/Desert-Bus) 和[雪天](https://www.roblox.com/games/117061191865242)。在窗口最上方切换游戏，两款游戏各有一套界面和配色。键位、余音长度和时序限制都只针对这两款游戏设计和实测过。其他 Roblox 吉他游戏的键位可能不同，不在支持和测试范围内。

<img src="assets/snowday.zh-CN.png" alt="雪天的界面：歌曲栏、指板和指法谱">

## 快速上手

1. 在 [Releases](https://github.com/Akureyri-i/sloppy-player/releases/latest) 下载 `SloppyPlayer-1.2.0-win64.zip`，解压到任意位置。
2. 运行 `SloppyPlayer.exe`，打开乐谱（或把文件拖进窗口）。
3. 选择“试听”，听一遍编配结果。
4. 按 **F1**，在 3 秒内切换到游戏并拿好吉他。**F2** 暂停，**F3** 停止。

在雪天中演奏时，先在窗口最上方选择“雪天”，再按“导入步骤”把歌曲导入游戏并选择它。步骤和各项设置见[使用指南](USER_GUIDE.zh-CN.md)。

> [!IMPORTANT]
> Sloppy Player 会模拟键盘输入。使用前请自行了解 Roblox 及所在游戏的规则，风险自负。本项目与 Roblox 公司及 Desert Bus、雪天的开发者无关。

## 技术亮点

**钢琴谱也能弹。** 钢琴曲横跨七个八度，Roblox 的吉他只有三个半。Sloppy Player 不把放不下的音直接扔掉：本地音乐模型（M2BERT）读谱，判断哪些音属于同一个声部；优化器再按八度移动音符，让每个声部保持连贯、乐句保持原来的走向。以《枫叶拉格》为例，2,568 个音弹出了 2,567 个，其中 384 个移了八度。在巴赫众赞歌上，声部模型找到同一声部下一个音的准确率是 97.3%。

**可以改成吉他独奏的样子。** “吉他化”留下吉他独奏的骨架：旋律、低音，以及每个和弦的根音与三音。疏密和音区按 403 首真人吉他编配的统计来定；在 96 首带歌词的钢琴谱上，它找出了 98.1% 的演唱音。

**照吉他谱弹。** 打开带六线谱的 MusicXML，雪天会用谱上的弦和品演奏，闷音（X）用击弦键弹，琶音从低到高依次弹出。同一把吉他的五线谱和六线谱只读一遍。

**雪天的每首曲子有自己的指法。** 选择“曲谱”演奏方式，播放器会为整首曲子安排指法，编成一首可以导入游戏的歌曲，按键约为通用方式的四分之一到三分之一。歌曲码里带着整份演奏：朋友粘贴到自己的播放器里就能弹；没有播放器的人，可以照导出的手弹谱自己弹。

**毫秒级的时间精度。** 每个音都在它在曲中的时刻按下。演奏时发键线程用最高优先级和高精度计时器，Python 解释器每 0.5 ms 就切换一次线程。在 Desert Bus 中的一次测试录音里，95% 的时刻与计划相差不到 2.6 ms。

**按每款游戏的实际行为设计。** 在 Desert Bus 中，每个音都发品位键和弦键；各根弦独立松开，其他弦上的音继续响。44 个音高的余音长度都实测过；如果某个音正好落在游戏会“吞掉”重复音的时刻，就把它挪开一点，通常不到 50 ms。在雪天中，同一根弦再弹一次，前一个音就会停下，所以选弦时会尽量让还在响的音响完，并写出有多少个音被截短。

**全部在你的电脑上运行。** 模型随程序附带，用 CPU 运行，不需要显卡，不需要账号，没有遥测，程序也从不联网。一首普通长度的曲子几秒就能编配好。

<div align="center">
<img src="assets/keyboard.zh-CN.gif" alt="演奏中的键盘视图：品位键和弦键随按下亮起" width="720">
</div>

<div align="center">
<a href="https://www.youtube.com/watch?v=5cWug4iWrBU"><img src="assets/video.jpg" alt="Sloppy Player 演示视频" width="720"></a>
<br><sub>视频用 1.0 版录制，现在的界面已经更新。</sub>
</div>

## 功能

<table>
<tr>
<td width="50%" valign="top">
<img src="assets/keys.zh-CN.png" alt="按键视图">
<p><b>三种编配方式。</b>“还原”保留整首内容，“吉他化”留下吉他骨架，“原样演奏”什么都不改。“简化”、“速度”（0.25–4×）和音轨选择可以调整结果。界面会写出弹奏了多少个音、多少个音移动了八度，以及有些音不弹奏的原因。</p>
</td>
<td width="50%" valign="top">
<img src="assets/listen.zh-CN.png" alt="试听窗口">
<p><b>先试听。</b> 从任意位置播放编配后或原曲，用 Windows 自带的 MIDI 音色或你自己的 SFZ、SF2、SF3 音色包。</p>
</td>
</tr>
<tr>
<td valign="top">
<img src="assets/export.zh-CN.png" alt="导出 ml3czus-autoplayer 乐谱">
<p><b>打开与导出。</b> 支持 MIDI、MusicXML（.musicxml、.mxl，反复与跳转按演奏顺序展开）和 ml3czus-autoplayer 乐谱，乐谱也可以直接粘贴文字。可导出按原谱小节写的 MIDI、带六线谱的 MusicXML、ml3czus-autoplayer 乐谱，或雪天的歌曲码。</p>
</td>
<td valign="top">
<img src="assets/settings.zh-CN.png" alt="编配设置与分析详情">
<p><b>看得到怎么编的。</b> 分析详情列出保留的音、移八度、起音推迟和模型的参与情况，也可以导出为报告。</p>
</td>
</tr>
</table>

**演奏时不用切回播放器。** 游戏上方的悬浮窗显示歌名、时间和进度，可以随时暂停或停止，也可以拖到不挡视线的位置。

<img src="assets/themes.zh-CN.png" alt="七套配色">

配色默认跟随游戏，Desert Bus 和雪天各有一套，也可以选择霜白、宣纸、夜幕、琥珀或霓虹。界面支持七种语言：English、Español、Português (Brasil)、Русский、Bahasa Indonesia、简体中文、繁體中文。

## 常见问题

<details>
<summary><b>什么样的乐谱效果最好？</b></summary>

任何 MIDI 或 MusicXML 文件都能打开和编配，但效果有好有坏。效果最好的是：

- 钢琴独奏谱和钢琴改编谱（流行、动漫、游戏音乐，以及大多数古典钢琴曲）；
- 用打谱软件（MuseScore 等）写的乐谱，或节奏整齐的 MIDI；
- 吉他谱：请用 MusicXML（.mxl）。它记下了弦、品、闷音和琶音，MIDI 没有这些内容。

以下情况效果会差一些：

- **音特别密**：同时按很多音，或多个声部一起快速跑动。游戏只有六根弦，每次按键 Windows 也要花零点几毫秒，大和弦会分几批快速按下，有些音可能弹不出来；
- **管弦乐或音轨很多的谱子**：全部内容要塞进三个半八度，声部会挤在一起。可以取消选中不需要的音轨；
- **现场演奏录下来的 MIDI**：节奏不均、踏板很重，和弦和乐句容易糊在一起；
- **旋律不在最上面**（在低音或中间声部）：“吉他化”可能跟错旋律。可以在“设置”的“编配”页中指定旋律音轨；
- **同一个音重复得非常快**：游戏可能吞掉其中一部分。

听起来太挤时，可以试试“简化”、降低“速度”、少选几条音轨，或者换成“吉他化”，再试听一遍。

想自己为 Desert Bus 扒谱或改谱，请看[制谱指南](SCORE_GUIDE.zh-CN.md)。
</details>

<details>
<summary><b>播放器在演奏，游戏却没有反应，在游戏中按 F1、F2 和 F3 也没有反应。</b></summary>

Roblox 很可能正以管理员身份运行，Windows 会拦住普通程序发给它的按键。播放器发现这种情况时会停下来说明。可以关闭 Roblox 再用普通方式打开，或者关闭 Sloppy Player，右键选择它的图标，再选择“以管理员身份运行”。
</details>

<details>
<summary><b>Windows 提示“Windows 已保护你的电脑”。</b></summary>

程序没有代码签名。选择 **更多信息**，再选择 **仍要运行**。如果你更放心自己构建，完整源码都在这个仓库里。
</details>

<details>
<summary><b>杀毒软件报毒怎么办？</b></summary>

有少数杀毒引擎会报毒，给出的是笼统的名称。用 PyInstaller 打包、又会模拟按键的程序，容易被推测规则当成可疑程序。请只从 [Releases](https://github.com/Akureyri-i/sloppy-player/releases) 下载：每个版本的页面都有 VirusTotal 报告和 SHA-256 校验值，可以核对下载的文件是不是原版。你也可以用这里的源码自己构建。
</details>

<details>
<summary><b>怎么更新到新版本？</b></summary>

关闭播放器，把新版本解压到新文件夹，再删掉旧文件夹。设置不在程序文件夹里，会保留下来。

从 1.1.0 或更早的版本更新时：按键时长、间隔和音高校准以前按曲子保存，现在适用于所有曲子。如果以前改过，请在“设置”的“按键”页中重新设置一次。
</details>

<details>
<summary><b>分析模型是什么？</b></summary>

它是 M2BERT 音乐模型的精简版，随程序附带。它判断哪些音属于同一个声部、哪条是旋律：“还原”移八度时声部更连贯，“吉他化”选旋律更可靠。
</details>

<details>
<summary><b>编配要多久？</b></summary>

超出吉他音域的曲子，第一次打开时要用模型分析：一般 1–5 秒，较慢的电脑会久一些。结果会保留，再次打开或更改设置时更快。
</details>

<details>
<summary><b>设置保存在哪里？</b></summary>

设置在 `%APPDATA%\SloppyPlayer`，分析缓存在 `%LOCALAPPDATA%\SloppyPlayer`。删掉程序文件夹和这两个文件夹，就全部清除了。
</details>

<details>
<summary><b>可以添加或修改翻译吗？</b></summary>

可以。把语言文件（例如 `fr.json`，格式同 [guitar_player/locales](guitar_player/locales)）放进 `%APPDATA%\SloppyPlayer\languages\`，或者提交 pull request。
</details>

<details>
<summary><b>从源码构建</b></summary>

64 位 Windows 上的 Python 3.12。

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python launch.py
```

模型在 `models/m2bert/`。编配中最耗时的计算在 `guitar_player/kernel.cpp`，已编译成 `kernel.dll`；改动源码后，用 `tools/build_kernel.py`（需要 Visual Studio 2022）重新编译。`tools/build_exe.py` 用来打包 Windows 发布版。

测试：`.venv\Scripts\python -m unittest discover -s tests`

打包发布版时，请使用单独的环境，以免打包进别的库：

```
python -m venv .venv-build
.venv-build\Scripts\python -m pip install -r requirements.txt pyinstaller==6.22.3
.venv-build\Scripts\python tools/build_exe.py
```

正式发布的程序使用不带 OpenBLAS 的 NumPy，能小 20 MB，编译命令写在 `tools/build_exe.py` 开头。

`models/m2bert/` 里两个小模型的训练脚本在 `tools/`，说明见[模型说明](models/m2bert/MODEL_CARD.md)；训练数据不在仓库中。
</details>

## 致谢

Sloppy Player 建立在以下工作之上。详情与许可见 [THIRD_PARTY.md](THIRD_PARTY.md)。

**模型与数据**

- **M2BERT**：Jun-You Wang, Li Su. *Improving BERT for symbolic music understanding using token denoising and pianoroll prediction.* ISMIR 2025。[代码](https://github.com/york135/M2BERT)、[权重](https://github.com/york135/M2BERT_files)。编配用的音符编码器。
- **ModernBERT**（Warner et al., 2024）：M2BERT 所基于的编码器配置。
- **POP909**（Wang et al., ISMIR 2020）：声部角色模型的训练数据。
- **music21** 收录的巴赫众赞歌（Cuthbert & Ariza, ISMIR 2010）：音线连接模型的训练数据。
- **AnimeTAB**（Zhou, Ju & Xie, 2022）：“吉他化”所用的吉他织体统计。
- **PDMX**（Long et al., 2024）、**MERT**（Li et al., ICLR 2024）和 **FluidR3_GM** 音色库：开发中用于评估和调整编配。截图里的《枫叶拉格》是 PDMX 中的公有领域乐谱。

**方法**

- Uitdenbogerd & Zobel, ACM Multimedia 1999：取最高音的 skyline 旋律法。
- Nakamura & Sagayama, ICMC 2015：来自人工钢琴缩编统计的移八度代价。
- Hsiao & Su, ISMIR 2021；Karystinaios, Foscarin & Widmer, IJCAI 2023：把声部看作音符之间的连接。
- Kosta et al., ISMIR 2022：旋律识别的音符特征。

**格式与工具**

- [ml3czus-autoplayer](https://github.com/ml3czus/ml3czus-autoplayer)（@ml3czus_）：Sloppy Player 读写的乐谱格式。
- [MIDIPlusPlus](https://github.com/Zephkek/MIDIPlusPlus)：参考了它的发键代码。
- MusicXML（W3C 乐谱记谱社区组）。
- PySide6 / Qt、ONNX Runtime、NumPy、mido、keyboard、tinysoundfont、PyInstaller；转换和训练模型用到 PyTorch、Transformers、safetensors 和 ONNX。

## 许可证

Copyright (C) 2026 Akureyri

Sloppy Player 是自由软件，按 [GNU 通用公共许可证 第 3 版或更高版本](LICENSE) 发布。M2BERT 编码器不受此许可证约束，经其作者许可随附。
