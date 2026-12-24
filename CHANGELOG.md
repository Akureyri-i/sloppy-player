# Changelog

## 1.2.0

- Snowday support: choose the game at the top of the window. Each game has an interface and colours of its own; Snowday's shows a fretboard, a tab and the fingerings of its song, and the notes cut short by the next note on their string.
- Two play styles for Snowday: General plays every piece with one song you import once; Song makes a song of its own for each piece, with about a third of the key presses.
- Share a Snowday song by its code: it carries the whole performance, so another player only has to paste it. The exported file also has a sheet for playing by hand.
- New look: every string has its own colour in all views, played notes fade, and F1, F2 and F3 are buttons beside a progress bar that shows the whole piece.
- A floating window shows the piece, the time and the progress over the game, with pause and stop. It can be turned off in Settings.
- Key times now hold for every piece, and the pitch calibration for every piece in the same game. Values saved with single pieces are no longer used.
- The player uses almost no CPU while it waits, remembers the size of its window and the last folder, and can be used with the keyboard alone.
- Guitar tabs: a guitar written as both notation and tab is read once; in Snowday, As written keeps the tab's strings and frets, also with a capo or another tuning, and muted strums (X) are played on the slap key; chords marked as arpeggios are rolled in both games.
- The player says so when Roblox runs as administrator and Windows blocks its keys.
- Much smaller: the program with the analysis model inside is about a sixth of version 1.1.0's download.
- Much faster: a piece is usually arranged in one to five seconds the first time, instead of ten seconds to over a minute.
- A new, smaller analysis model follows voices and melodies at least as well as the old one. Many pieces are arranged a little differently.
- Guitar style no longer depends on how busy the computer is.
- Chinese, Japanese and Russian track names in MIDI files are shown correctly.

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
