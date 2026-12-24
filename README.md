<div align="center">

<img src="assets/logo.svg" width="140" alt="Sloppy Player logo">

# Sloppy Player

**A MIDI and MusicXML guitar player for [Desert Bus](https://www.roblox.com/games/14662419251/Desert-Bus) and [Snowday](https://www.roblox.com/games/117061191865242) on Roblox.**
Arranged for the guitar's six strings, played with millisecond timing.

[![Release](https://img.shields.io/github/v/release/Akureyri-i/sloppy-player?style=flat-square&color=4a4ed3)](https://github.com/Akureyri-i/sloppy-player/releases)
[![Downloads](https://img.shields.io/github/downloads/Akureyri-i/sloppy-player/total?style=flat-square&color=4a4ed3)](https://github.com/Akureyri-i/sloppy-player/releases)
[![Stars](https://img.shields.io/github/stars/Akureyri-i/sloppy-player?style=flat-square&color=4a4ed3)](https://github.com/Akureyri-i/sloppy-player/stargazers)
[![License](https://img.shields.io/github/license/Akureyri-i/sloppy-player?style=flat-square&color=4a4ed3)](LICENSE)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-4a4ed3?style=flat-square)
![Vibe coded](https://img.shields.io/badge/vibe-coded-8d91f6?style=flat-square)

[![Download](https://img.shields.io/badge/Download-SloppyPlayer%201.2.0-4a4ed3?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/Akureyri-i/sloppy-player/releases/latest)
[![User guide](https://img.shields.io/badge/User%20guide-read-6f73ee?style=for-the-badge)](USER_GUIDE.md)
[![简体中文](https://img.shields.io/badge/简体中文-阅读-8d91f6?style=for-the-badge)](README.zh-CN.md)

</div>

> [!NOTE]
> **Sloppy Player is a vibe-coded project.** All of its code was written by AI models: GPT 6 Astra, Claude Opus 5.5 and Claude Opus 5.6. Akureyri directed the work and made the decisions, but did not write the code.

<img src="assets/hero.png" alt="Sloppy Player main window: the notes view and arrangement panel of Desert Bus">

## Made for Desert Bus and Snowday

Sloppy Player is built for the guitars in two Roblox experiences: [Desert Bus](https://www.roblox.com/games/14662419251/Desert-Bus) and [Snowday](https://www.roblox.com/games/117061191865242) (雪天). Switch games at the top of the window; each game has an interface and colours of its own. Key layouts, note lengths and timing limits were designed and measured for these two games only. Other Roblox guitar games may use a different layout and are not supported or tested.

<img src="assets/snowday.png" alt="The Snowday interface: the song bar, the fretboard and the fingerings">

## Quick start

1. Download `SloppyPlayer-1.2.0-win64.zip` from [Releases](https://github.com/Akureyri-i/sloppy-player/releases/latest) and unzip it anywhere.
2. Run `SloppyPlayer.exe` and open a score (or drag it onto the window).
3. Select **Listen** to hear the arrangement.
4. Press **F1**, switch to the game within 3 seconds and hold the guitar. **F2** pauses, **F3** stops.

For Snowday, choose it at the top of the window, then follow **How to import** to import the song and select it. The [user guide](USER_GUIDE.md) has the steps and explains every setting.

> [!IMPORTANT]
> Sloppy Player simulates keyboard input. Check the rules of Roblox and of the experience you play in before using it; you use it at your own risk. This project is not affiliated with Roblox Corporation or the developers of Desert Bus or Snowday.

## Highlights

**Piano scores become playable.** A piano piece spans seven octaves; the guitar in Roblox has three and a half. Sloppy Player does not throw away what does not fit. A local music model (M2BERT) reads the score and scores which notes belong to the same voice, and an optimiser moves notes by octaves so that every voice stays connected and phrases keep their shape. In *Maple Leaf Rag*, 2,567 of its 2,568 notes are played, 384 of them moved by an octave or more. On Bach chorales the voice model finds the next note of a voice 97.3% of the time.

**A guitar arrangement when you want one.** *Guitar style* keeps a solo-guitar skeleton: the melody, the bass, the root and third of each chord. Its density and register follow statistics from 403 human guitar arrangements; its melody line found 98.1% of the sung notes in 96 piano scores with lyrics.

**Guitar tabs as they are written.** Open a MusicXML file with a tab: in Snowday the player uses its strings and frets, plays muted strums (X) on the slap key and rolls the chords marked as arpeggios. A guitar written as both notation and tab is read once.

**A fingering for every piece in Snowday.** In the *Song* play style the player works out the fingering of the whole piece and turns it into a song you import into the game, with a quarter to a third of the key presses. The song code carries the whole performance: a friend pastes it into their player and it plays; someone without the player can follow the exported hand sheet.

**Millisecond timing.** Every note is pressed at its own time in the score. During playback the key thread runs at the highest priority with high-resolution timers, and the interpreter switches threads every 0.5 ms. In a test recording made in Desert Bus, 95% of the moments started within 2.6 ms of schedule.

**Built around how each game behaves.** In Desert Bus every note sends its fret key and its string key, and strings are released independently, so other notes keep ringing. The length of each of its 44 pitches was measured: a note that would land where the game swallows a repeated pitch is moved slightly, usually by less than 50 ms. In Snowday a string stops its last note when it is plucked again, so the player chooses strings that let notes ring on where it can, and says how many are cut short.

**Everything runs on your computer.** The model comes with the program and runs on the CPU; no GPU, no account, no telemetry, and the program never goes online. A typical piece is arranged in a few seconds.

<div align="center">
<img src="assets/keyboard.gif" alt="Keyboard view during playback: fret and string keys light up as they are pressed" width="720">
</div>

<div align="center">
<a href="https://www.youtube.com/watch?v=5cWug4iWrBU"><img src="assets/video.jpg" alt="Sloppy Player demo video" width="720"></a>
<br><sub>Recorded with version 1.0. The interface has changed since.</sub>
</div>

## Features

<table>
<tr>
<td width="50%" valign="top">
<img src="assets/keys.png" alt="Keys view">
<p><b>Three arrangements.</b> <i>Faithful</i> keeps the whole score, <i>Guitar style</i> a guitar skeleton, <i>As written</i> changes nothing. <b>Simplify</b>, <b>Speed</b> (0.25–4×) and the track list adjust the result; the panel says how many notes are played, how many moved by an octave, and why any are left out.</p>
</td>
<td width="50%" valign="top">
<img src="assets/listen.png" alt="Listening window">
<p><b>Listen first.</b> Play the arrangement or the original from any point, with the MIDI sounds built into Windows or your own SFZ, SF2 or SF3 sound pack.</p>
</td>
</tr>
<tr>
<td valign="top">
<img src="assets/export.png" alt="ml3czus-autoplayer sheet export">
<p><b>Open and export.</b> MIDI, MusicXML (.musicxml, .mxl, repeats and jumps unfolded) and ml3czus-autoplayer sheets, which can also be pasted in as text. Export to MIDI on the score's bars, MusicXML with notation and tab, an ml3czus-autoplayer sheet, or a Snowday song code.</p>
</td>
<td valign="top">
<img src="assets/settings.png" alt="Arrangement settings with analysis details">
<p><b>See how it was arranged.</b> Analysis details list the notes kept, the octave moves, onset delays and the model's part in the result, and can be saved as a report.</p>
</td>
</tr>
</table>

**Stay in the game while it plays.** A floating window over the game shows the piece, the time and the progress, with buttons to pause and stop. Drag it wherever it is out of the way.

<img src="assets/themes.png" alt="Seven colour schemes">

By default the colours match the game: Desert Bus and Snowday each have their own. You can also choose Frost, Rice paper, Night, Amber or Neon. The interface comes in seven languages: English, Español, Português (Brasil), Русский, Bahasa Indonesia, 简体中文, 繁體中文.

## FAQ

<details>
<summary><b>Which scores work best?</b></summary>

Any MIDI or MusicXML file can be opened and arranged, but some sound better than others. Best results come from:

- solo piano scores and piano arrangements (pop, anime and game music, most classical piano pieces);
- scores written in notation software (MuseScore and the like) or MIDI files with clean, even timing;
- guitar tabs, as MusicXML (.mxl): it keeps the strings, frets, muted strums and arpeggios, which MIDI does not have.

Expect a weaker result with:

- **very dense music**: many notes at once or fast runs in several hands. The game has six strings, and every key press takes Windows a fraction of a millisecond, so large chords are pressed in quick groups and some notes may be left out;
- **orchestral or many-track scores**: everything has to fit into three and a half octaves, so voices crowd together. Untick the tracks you don't need;
- **MIDI recorded from a live performance**: uneven timing and heavy pedal blur chords and phrases;
- **a melody that is not on top** (in the bass or an inner voice): *Guitar style* may follow the wrong line. Choose the melody track in Settings, on the Arrangement page;
- **the same note repeated very fast**: the game can swallow some of the repeats.

When a piece sounds crowded, try *Simplify*, a lower *Speed*, fewer tracks or *Guitar style*, and listen again.
</details>

<details>
<summary><b>The player is playing, but nothing happens in the game, and F1, F2 and F3 do nothing there either.</b></summary>

Roblox is most likely running as administrator: Windows then blocks the keys an ordinary program sends to it. The player stops and says so when it finds this. Close Roblox and open it the normal way, or close Sloppy Player, right-click its icon and choose **Run as administrator**.
</details>

<details>
<summary><b>Windows says "Windows protected your PC".</b></summary>

The program is not code-signed. Click **More info**, then **Run anyway**. The full source is in this repository if you prefer to build it yourself.
</details>

<details>
<summary><b>My antivirus reports the program.</b></summary>

A few antivirus engines flag it with generic names. Programs that are packaged with PyInstaller and send key presses often look suspicious to rules that guess. Download only from [Releases](https://github.com/Akureyri-i/sloppy-player/releases): each version's page has its VirusTotal report and the SHA-256 checksums, so you can check that your file is the original one. You can also build the program from the source here.
</details>

<details>
<summary><b>How do I update to a new version?</b></summary>

Close the player, unzip the new version into a new folder and delete the old folder. Your settings are kept, because they are not in the program folder.

From version 1.1.0 or older: key times and pitch calibration used to be saved with each piece and now hold for all of them. If you had changed them, set them once more in Settings, on the Keys page.
</details>

<details>
<summary><b>What is the analysis model?</b></summary>

It is a shortened version of the M2BERT music model, and it comes with the program. It follows which notes belong to the same voice and finds the melody, so *Faithful* keeps voices connected when it moves notes by octaves and *Guitar style* picks the melody reliably.
</details>

<details>
<summary><b>How long does arranging take?</b></summary>

A piece that does not fit the guitar's range is analysed with the model the first time it is opened: usually one to five seconds, longer on a slow computer. The result is kept, so opening the piece again or changing a setting is faster still.
</details>

<details>
<summary><b>Where are my settings?</b></summary>

Settings are in `%APPDATA%\SloppyPlayer`, the analysis cache in `%LOCALAPPDATA%\SloppyPlayer`. Deleting the program folder and these two folders removes everything.
</details>

<details>
<summary><b>Can I add or fix a translation?</b></summary>

Yes. Put a language file (for example `fr.json`, in the format of [guitar_player/locales](guitar_player/locales)) in `%APPDATA%\SloppyPlayer\languages\`, or open a pull request.
</details>

<details>
<summary><b>Build from source</b></summary>

Python 3.12, 64-bit, on Windows.

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python launch.py
```

The models are in `models/m2bert/`, and the arranger's inner loops in `guitar_player/kernel.cpp`, already built as `kernel.dll`; after changing the source, `tools/build_kernel.py` builds it again with Visual Studio 2022. `tools/build_exe.py` makes the Windows release.

Tests: `.venv\Scripts\python -m unittest discover -s tests`

Release build, in an environment of its own so that nothing else is packed:

```
python -m venv .venv-build
.venv-build\Scripts\python -m pip install -r requirements.txt pyinstaller==6.22.3
.venv-build\Scripts\python tools/build_exe.py
```

The published release uses a NumPy built without OpenBLAS, which makes the program 20 MB smaller; the command is at the top of `tools/build_exe.py`.

The training scripts for the two small models in `models/m2bert/` are in `tools/`; see the [model card](models/m2bert/MODEL_CARD.md). Their training data is not included.
</details>

## Acknowledgements

Sloppy Player stands on the following work. Details and licenses: [THIRD_PARTY.md](THIRD_PARTY.md).

**Models and data**

- **M2BERT**: Jun-You Wang, Li Su. *Improving BERT for symbolic music understanding using token denoising and pianoroll prediction.* ISMIR 2025. [Code](https://github.com/york135/M2BERT), [weights](https://github.com/york135/M2BERT_files). The note encoder of the arranger.
- **ModernBERT** (Warner et al., 2024): the encoder configuration M2BERT builds on.
- **POP909** (Wang et al., ISMIR 2020): training data for the voice-role model.
- **music21**'s Bach chorales (Cuthbert & Ariza, ISMIR 2010): training data for the voice-link model.
- **AnimeTAB** (Zhou, Ju & Xie, 2022): guitar texture statistics behind *Guitar style*.
- **PDMX** (Long et al., 2024), **MERT** (Li et al., ICLR 2024) and the **FluidR3_GM** sound font: used during development to evaluate and tune arrangements. *Maple Leaf Rag* in the screenshots is a public-domain score from PDMX.

**Methods**

- Uitdenbogerd & Zobel, ACM Multimedia 1999: the "skyline" (top note) melody.
- Nakamura & Sagayama, ICMC 2015: octave-move costs from human piano reductions.
- Hsiao & Su, ISMIR 2021; Karystinaios, Foscarin & Widmer, IJCAI 2023: voices as links between notes.
- Kosta et al., ISMIR 2022: note features for melody identification.

**Formats and tools**

- [ml3czus-autoplayer](https://github.com/ml3czus/ml3czus-autoplayer) by @ml3czus_: the sheet format Sloppy Player reads and writes.
- [MIDIPlusPlus](https://github.com/Zephkek/MIDIPlusPlus): its key-sending code was studied as a reference.
- MusicXML (W3C Music Notation Community Group).
- PySide6 / Qt, ONNX Runtime, NumPy, mido, keyboard, tinysoundfont, PyInstaller; PyTorch, Transformers, safetensors and ONNX to convert and train the models.

## License

Copyright (C) 2026 Akureyri

Sloppy Player is free software under the [GNU General Public License v3.0 or later](LICENSE). The M2BERT encoder is not covered by this license; it is distributed with its authors' permission.
