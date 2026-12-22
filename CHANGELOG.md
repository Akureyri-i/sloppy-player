# Changelog

## 1.2.0

- Snowday support: choose the game at the top of the window. Each game has an interface of its own; Snowday's shows the steps of its song, a fretboard and a tab, and the notes cut short by the next note on their string.
- Two play styles for Snowday: General plays every piece with one song you import once; Song makes a song of its own for each piece, with about a third of the key presses.
- Share a Snowday song by its code: it carries the whole performance, so another player only has to paste it. The exported file also has a sheet for playing by hand.
- Guitar tabs: a guitar written as both notation and tab is read once; in Snowday, As written keeps the tab's strings and frets, also with a capo or another tuning, and muted strums (X) are played on the slap key; chords marked as arpeggios are rolled in both games.
- The player says so when Roblox runs as administrator and Windows blocks its keys.
- Much smaller download: the analysis model is now optional. Install it in Settings → Arrangement (244 MB), or from a file you downloaded. Without it pieces are arranged with rules; most come out the same.
- Guitar style no longer depends on how busy the computer is, and is faster.
- First-time arranging is about twice as fast, and re-arranging after a settings change is faster too. Arrangements are unchanged.

## 1.1.0

- Smaller download: the model now runs on ONNX Runtime instead of PyTorch (zip 436 → 308 MB, 841 → 473 MB unpacked). Arrangements are the same.
- Guitar style no longer fails when cached analysis exists but PyTorch is not installed (running from source).

## 1.0.0

First release.

- Opens MIDI, MusicXML (.musicxml, .xml, .mxl) and ml3czus-autoplayer sheets; sheets can also be pasted in.
- Three arrangements: Faithful (default), Guitar style and As written, with Simplify, Speed and track selection.
- Model-assisted arrangement with M2BERT, running on the CPU.
- Listening window with the Windows MIDI synthesizer or SFZ / SF2 / SF3 sound packs.
- Export to MIDI, MusicXML (notation and tab) and ml3czus-autoplayer sheets.
- F1 / F2 / F3 hotkeys, automatic pause when Roblox is not in front.
- Interface in English, Español, Português (Brasil), Русский, Bahasa Indonesia, 简体中文 and 繁體中文.
