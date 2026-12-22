# Sloppy Player user guide

[简体中文](USER_GUIDE.zh-CN.md)

## Playing a piece

1. **Open score** (or drag a file onto the window): MIDI (.mid, .midi), MusicXML (.musicxml, .xml, .mxl) or an ml3czus-autoplayer sheet (.txt). A sheet or a [Snowday song code](#sharing-a-song) can also be pasted in with the clipboard icon at the top right. Wait until the bottom of the window says *Ready*.
2. To hear it first, click **Listen**. The listening window has its own position; switch between *Arranged* and *Original*; Space plays and pauses.
3. Click the play button at the bottom left or press **F1**, then switch to Roblox within 3 seconds and hold the guitar.
4. **F2** pauses and resumes; **F3** stops and goes back to the start. Playback also pauses itself when Roblox is not in front (Settings → Keys).

The overview at the bottom of the window is also the position bar. When stopped, drag it to choose where the next performance starts. During a performance (or while paused), dragging moves there and stays paused: F2 in the game continues at once; the play button in the player counts down 3 seconds first.

Settings are remembered per piece. **Restore defaults** appears after you change the arrangement settings; it leaves speed and key timing alone.

If Roblox runs as administrator, Windows blocks the keys the player sends to it. The player stops and tells you what to do when it finds this.

## Arrangement

Desert Bus shows the arrangement panel on the right at all times. In Snowday, **Adjust** in the Arrangement card opens it.

| Arrangement | What it does |
| --- | --- |
| **Faithful** (default) | Keeps as much of the score as possible. A piece already inside the guitar's range is played as written. Otherwise notes are moved by whole octaves: candidate layouts are compared by how much they keep, intervals, spacing between voices and timing. |
| **Guitar style** | Keeps a solo-guitar skeleton: the melody, then the bass, the root and third of each chord, then the rest, with a texture close to real guitar arrangements. The piece moves to the register guitar arrangements usually use (often an octave below a piano score). |
| **As written** | Changes no pitch. Notes outside the game's range are not played; the same pitch twice at one moment is played once. In Snowday, a tab for one guitar keeps its strings and frets (see [Guitar tabs](#guitar-tabs)). |

**Simplify** thins the music. In *Faithful* and *As written* it keeps every onset and thins chords evenly across the register. In *Guitar style*, above 0 it also thins the melody in dense passages (short notes on weak beats first); about 50% is closest to human guitar arrangements.

*Faithful* never guesses a melody and then deletes the accompaniment; only *Guitar style* uses melody detection. On solo piano the top note of each onset is the melody candidate, and a model decides whether there is a melody note there. You can name the melody track yourself in Settings → Arrangement.

**Speed** goes from 0.25× to 4×. **Tracks** chooses which tracks take part; percussion is left out unless you include it in Settings.

The panel shows how many notes are played and how many moved by octaves, and below that why any notes are missing.

### The first analysis

A piece that is not already inside the guitar's range is analysed with an optimiser, and with the analysis model if it is installed, the first time it is opened. This takes from a few seconds to a few minutes for long, dense pieces. The model loads in the background when the program starts. You can keep working meanwhile: changing speed, simplify or key timing does not interrupt the analysis, and afterwards only the key schedule is redone. Changing tracks starts a new analysis. F3 cancels it. Results are cached in `%LOCALAPPDATA%\SloppyPlayer`.

### The analysis model

The analysis model (M2BERT, 244 MB) follows which notes belong to the same voice and finds the melody: *Faithful* keeps voices connected when it moves notes by octaves, and *Guitar style* picks the melody more reliably. It is not part of the program download. Without it every piece is still arranged, with rules instead; most pieces come out the same or nearly the same. When a piece would use it, the arrangement panel offers to install it.

Install it in Settings → Arrangement: **Download**, or download `encoder.onnx` from [the model release](https://github.com/Akureyri-i/sloppy-player/releases/tag/model-1) in a browser and choose **Install from file…**. The file is checked (size and SHA-256) before it is used, and the current piece is arranged again with it. It is kept in `%LOCALAPPDATA%\SloppyPlayer\models`, also for later versions of the program; **Remove** deletes it. Downloading the model is the only thing the program does on the internet, and only when you click.

## Views

Desert Bus has three views; Snowday has its own (see [Snowday](#snowday)).

- **Notes**: the notes around the playing position. Grey areas are outside the guitar's range; a solid outline marks where a moved note was originally, a dashed outline a note that is not played, a grey cross a muted strum (X) of the score, which Desert Bus does not play.
- **Keys**: one row per string, with the fret key on each note.
- **Keyboard**: the real keyboard, showing the selected fret key and the string keys just pressed.

Ctrl + mouse wheel (on the view or the overview), or dragging the edges of the box in the overview, sets the time range from one second to the whole piece.

## Desert Bus keys

- String keys, low to high: **Z X C V B N**.
- Fret keys: `E R T Y U P - = [ ] F G H J K L ; ' M ,` (fret 0 to 19). M is a fret key; the highest string key is N.
- Range: MIDI 41 to 84.
- Every note sends its fret key (down, up) and then its string key, even when the fret does not change. Changing fret does not release other strings or wait.
- Strings are released independently. Defaults: string key held 25 ms, no extra gap between presses on the same string or of the same note.
- More than six notes at once are pressed in quick groups within the allowed onset delay (80 ms by default), so they may sound like a fast strum.

Settings → Keys:

- **Pitch calibration** (default 0) matches the key map to the pitches the game actually plays. It does not transpose the piece.
- **Reduce swallowed notes (experimental)**, on by default. If a pitch is pressed again just as its previous sound ends, the game may silence it, and keep silencing that pitch until there is a pause longer than the sound. With this option the few notes that would land at that moment are moved slightly, usually by less than 50 ms; only that note moves. Analysis details show how many were moved.
- **Play calibration** plays the six open strings so you can check the pitch in game.
- **Respond to F1 / F2 / F3 in other windows too**: the global hotkeys. When they are off, the keys work only in the player window.

## Snowday

Choose **Snowday** at the top of the window. The window turns ice blue and changes its layout: the steps along the top, the **Fretboard**, **Tab** and **Notes** views in the middle, and *Song in the game* and *Arrangement* on the right. **Adjust** in the Arrangement card opens the arrangement, Simplify, speed and tracks. The game you choose is remembered for every piece.

Snowday's guitar changes fingering through a *song* (歌曲): a list of steps, each with a fret for every string. **X** goes to the next step, **Z** back one, and a string key plays its string at the current step. The song the player uses has to be imported into the game first. **Play style** decides which song that is:

| Play style | What it does |
| --- | --- |
| **General** | One song named "Sloppy Player" for every piece; each step holds all six strings at one fret. Import it once per Roblox account. |
| **Song** | A song of its own for each piece; each step sets the fret of every string. About a third of the key presses of General, but every piece has to be imported. |

### Importing a song

1. Under *Song in the game*, choose **Copy import code** (General) or **Copy song code** (Song).
2. In Snowday equip the guitar, open Song (歌曲), choose Import code (导入码), paste and confirm.
3. Select the song in the list, then choose Play (演奏). The guitar must be in Advanced mode (高级) with the default keys.

**How to import** shows the steps again.

In the Song style, the song's name ends with a four-character code that stands for the whole arrangement: the same score with the same settings has the same code. Changing the arrangement, Simplify or the tracks changes the code, and the song has to be imported again; changing only the speed does not. The game keeps up to 32 songs; when it is full, delete ones you no longer use. A song holds at most 1,024 steps and 200 hand shapes. When a piece needs more, the player says so and plays it in the General style.

### Sharing a song

A song code of the Song style holds more than the fingerings: it carries the whole performance, when each note is played, on which string, and when to change the step.

- **With Sloppy Player**: send the song code. Pasted in with the clipboard icon at the top right, it plays exactly the same arrangement; no score is needed. A code exported again from the game works too. A song that was changed in the game does not, because it no longer matches its performance.
- **Without Sloppy Player**: choose **Export… → Snowday song code and hand sheet** and send the file. It holds the song code and a sheet for playing by hand: which keys to press on each beat and when to change the step.

The song contains a few fingerings whose names begin with "Sloppy Player". They store the performance and never come up while playing; please leave them in.

In the hand sheet one line is one bar, with `|` between the beats:

```
  2  - J [X]J - | K [X]K | [ZZ]K - , ,K | - , ,K -
```

Keys written together are pressed together; `[X]` or `[ZZ]` means press that first to change the step; `-` is nothing; `~` means the keys that follow go one after another; `,` is the slap key.

### Keys

- String keys, low to high: **H J K L ; '**. Range: MIDI 40 to 86 (frets 0 to 22).
- At the start, and when continuing after a pause, the player first presses Z until the first step.
- A string sounds one note at a time: a new note on a string stops the one before. The arrangement avoids this where it can and says how many notes are cut short. Dense pieces cut more; moving **Simplify** to the right cuts fewer.
- When you stop, the player presses **.** (mute), but only if Roblox is in front.
- Long runs of very fast key presses are spaced out slightly, to stay within the game's input-rate limit.

### Views

- **Steps** (along the top): a chord chart for each step in the Song style (songs that use the whole neck show the fret of each string as a number instead, the thinnest string on top), with its number in the song and, where the player goes back, the Z or X presses that lead to it; the coming frets in the General style. Click one to move the playing position there.
- **Fretboard**: where the left hand is, the notes still sounding, what changes at the next step (dashed circles), and the Z, X, slap and mute keys. A cross appears for a moment where a note was cut short.
- **Tab**: one row per string, with the fret of each note and how long it really sounds; muted strums are crosses. A cut-short part is a dashed line above the string. The top row shows the steps.
- **Notes**: as in Desert Bus, with each note drawn up to where it really stops.

*Reduce swallowed notes* and ml3czus sheet export are for Desert Bus and are hidden in Snowday.

## Guitar tabs

For a score with a tab, use MusicXML (.mxl or .musicxml). In MuseScore choose File → Export and the MusicXML format. MIDI has no room for strings, frets and arpeggio marks.

- **Notation and tab**: a guitar written on both is read once, the notes and their lengths from the notation, the strings and frets from the tab.
- **Muted strums (X)**: played in Snowday on the slap key, **,**. That key silences all six strings, so an X is skipped where another note should still be sounding. Desert Bus has no such key and leaves them out. Most of them are also recognised in MIDI files exported from MuseScore.
- **Arpeggio marks** (the wavy line): the chord is played from its lowest note to its highest, 28 ms from string to string. A downward arrow plays it from the highest.
- **Strings and frets**: with *As written* in Snowday and a single guitar playing, the tab's own strings and frets are used. Such tabs keep coming back to a few hand shapes, so in the Song style Z returns to earlier steps and the song gets much shorter. Several guitars at once would need the same strings, so the program chooses them.
- **Capo and other tunings** are worked into the frets: with a capo at 2, an open string becomes fret 2. Leave the game's own capo at 0. Notes below the lowest string of standard tuning cannot sound; the program says how many there are.
- To play only one of the guitars, clear the others under **Tracks**.
- Strum direction marks are ignored; the notes of a chord are played together.

## Listening

The **Sound** menu in the listening window, and Settings → Listening, choose between:

- **Default**: the Windows MIDI synthesizer.
- **Custom**: a sound pack you choose (.sfz, .sf2 or .sf3). SF2 / SF3 banks usually contain many instruments; pick one under *Instrument* (a guitar is chosen if there is one).

For custom sound packs there is a **Volume** slider and **Auto volume**. With auto volume on, the slider shows the level that matches the reference loudness; dragging the slider turns it off, ticking it again returns to the automatic level. Each pack and instrument remembers its own setting. Very loud peaks are softened.

The listening window shows the music, not what the game will sound like: the game has its own samples and note lengths.

## Export

**Export…** is below the arrangement panel in Desert Bus and in the Arrangement card in Snowday:

- **MIDI**: on the score's bars, time signatures and tempo (multiplied by the current speed), with the pitches the game will play, one track per string.
- **MusicXML (notation + tab)**: a guitar score with standard notation over a tab staff for the game's strings; the melody in one voice and everything else in another, aligned to 32nd notes or triplets. Saved as .musicxml or compressed .mxl.
- **ml3czus auto-play sheet**: opens a text box. **Copy all** and paste it into the ml3czus-autoplayer sheet box, or **Save as .txt**. Each step is 31 ms. The fret keys for frets 8 and 9 (`[` and `]`) cannot be written in this format because they are its chord brackets, so those notes move to another string; the box says how many. Desert Bus only.
- **Snowday song code and hand sheet**: saved as one text file for others (see [Sharing a song](#sharing-a-song)). Available in the Song play style.

The small timing adjustments made for the game (chords pressed in groups, delayed onsets, reduced swallowed notes) are part of playing and are not written into MIDI or MusicXML. Neither are the score's muted strums (X) and arpeggio marks.

## ml3czus-autoplayer sheets

Sheets are read as the format defines them (`Key delay`, `[...]`, `-`, `|` and so on). A single `[` or `]` is a bracket, not a key, so it is skipped and the arrangement panel says so. With *As written* the sheet's own strings and frets are played (if one string is pressed twice in one step, the second press follows shortly after); the other arrangements arrange the notes again.

## Other settings

- **Appearance**: colours (Frost, Rice paper, Night, Amber, Neon) and language. A new language takes effect after a restart. On first start the program follows the Windows language.
- **Arrangement**: the arrangement engine (the model-assisted joint arrangement is the default; the others are for comparison), octave shift, maximum notes per chord, melody track, the analysis model, analysis details and the analysis report.

Settings are stored in `%APPDATA%\SloppyPlayer`. To add or correct a translation, put a language file (for example `fr.json`, in the format of the files in `guitar_player/locales/`) in `%APPDATA%\SloppyPlayer\languages\`.

## Supported files

MIDI type 0 and 1 with tempo and time signature changes and the sustain pedal. MIDI type 2 and SMPTE timing are refused with a message. MusicXML score-partwise, including repeats, endings, D.S. / D.C., Coda and Fine; a guitar written as both notation and tab is read once (see [Guitar tabs](#guitar-tabs)). Grace notes are not played.
