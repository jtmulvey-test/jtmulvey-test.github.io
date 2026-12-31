# JM Photography site

Static GitHub Pages site (repo `jtmulvey-test/jtmulvey-test.github.io`), deployed from `main`.
Images live on pCloud, not in the repo: `https://filedn.com/lbA2Vsf4s7Fj5KoVfXs5UL4/` (folders `JM_Photos`, `JM_Tabs`).

## Rules

- Push only when Justin says so. When he does, commit straight to `main` and push.
- Never commit, paste or log a GitHub token (`ghp_` / `github_pat_`). Scan the diff for both before every commit.
  The tab editor's token lives only in the browser (its ⚙ dialog).
  The backup gist's ID is in `gist_id.txt` (gitignored, read-only access: the secret gist is readable without a token).
- Never modify source files in `music_website\tabs` except when asked to save a PDF there (with its `.play.json`).
  Check with SHA-256 before and after when running anything that reads them.
- Python: use `C:\Users\Han Solo\.conda\envs\py312\python.exe` (has pymupdf, verovio).
  Anaconda's `C:\Users\Anaconda\python.exe` has PIL/numpy.

## Pages

- `index.html`, `gallery.*`, `mobile-gallery.*`, `collections.*`, `about.html`: photo site.
  Photo data: `data/generate_thumbnails.py` (reads `...\Pictures\photography\JM_Photos`) -> `data/collections.json`.
- `tabs.html`: tab viewer. Reads `data/tabs.json`, shows page images from pCloud `JM_Tabs/`.
  Sections follow `tabs.json` order; `original_arrangements` first, `additional_tabs` hidden until "Show all tabs".
  Folder labels: `FOLDER_NAMES` in `tabs.html`.
  Player (desktop only): the ▶ chip shows the same card as the editor's (Whole tab / Select bars, Loop, Count-in, Met,
  BPM with Tap, sound, capo, swing; P plays/pauses). Only for tabs with `"play"` in tabs.json.
  It plays `data/play/<folder>/<slug>.json` (notes already in playing order) and highlights the bar on the page images;
  a click on a bar plays from there (Select bars: sets the range, Shift+click its end). Sounds as in the tab editor (its chosen sound if set).
- `tab-editor.html`: text tab editor, saved in the browser's localStorage (per site address) and backed up to a Gist.
  Display-only toggle: Expanded view. A space in a staff line is a zero-time blank column.
  + Tie (Alt+T) draws `╭───╮` over the selected notes on the chord line (added if missing); same selection again removes it.
  Player card in the sidebar (Alt+P play/pause; loop selection, count-in, Met (metronome), its own BPM): reads the tab like the PDF converter; nylon samples from
  gleitz.github.io/midi-js-soundfonts (3 soundfonts), synth fallback. Bass strings ring to the bar end.

- `recorder.html`: recorder / editor ("● Record" next to Tab editor in the tab viewer). Self-contained, nothing uploaded.
  Records the mic raw (browser echo cancellation / noise suppression / auto gain off) via an AudioWorklet; takes live in
  IndexedDB `jm-recorder`. Edits are non-destructive: `kept` source ranges (6 ms crossfades), splits, markers; undo.
  Multitrack on (Settings) also adds Volume (±12 dB), Stereo (pan) and Offset (±250 ms): always the open track's own
  (`TRACK_KEYS`, also with Knobs adjust All tracks); volume and stereo play and export, Offset shifts the track when tracks play together.
  Knobs: Noise (spectral reduction in a worker, profile from the quietest frames), Lows, Highs, Studio (macro: low cut,
  EQ, compression, room reverb), applied on playback and on export (WAV, or MP3 via `data/vendor/lame.min.js`:
  lamejs 1.2.1 from npm, LGPL, credited in the export menu).
  Google Drive backup: `GOOGLE_CLIENT_ID` in recorder.html (OAuth "Web application" client in Justin's Google Cloud
  project; JS origins `https://jtmulvey-test.github.io`, `http://localhost:8000`, `http://127.0.0.1:8000`). Scope `drive.file`, folder "JM Recorder": per take `<name> (<id>).wav` (24-bit, uploaded once) and
  `.json` (overwritten on each backup, no versions; one-time warning).
  Sidebar "Example" section (under the takes): "Load the example recording" loads `data/recorder/example.jmrec` (Justin's take, renamed, id "example").
  Export menu "Full take · .jmrec" saves the open take with its edits and settings (header JSON + raw float32 audio;
  the format can hold several takes); Open file loads it (takes already there skipped).
  `example.jmrec` carries its audio as an MP3 instead (mono 128 kbps, 0.8 MB): header fields `mp3` (bytes) and `align`
  (samples of the original, `decodeMp3Take` uses them to undo the decoder's delay so the cuts stay in place).
  Edit buttons: Keep only, Restore, Split, then a trash button (deletes the selection, like Delete; there is no Cut button;
  with nothing selected and the waveform on show it asks, then deletes everything on the take / track: `askDeleteAll`).
  Deleting everything is allowed: the take is empty until Undo or Show cuts (export refuses); ● then records into it
  (replacing its audio), as into an empty take or new track. No selection text under the timeline.
  The input meter holds a line at the loudest level since the last ● (`meterMax`); on phones it sits just above the play bar.
  Long press on a phone knob shows a short tip (`short` in `KNOBS`). A long press on a knob's value (any device) opens a box to type it
  (`typeKnob`, `knobParse`: numbers, Off / Dry / Centre, L 20 / R 20; clamped; Enter or tapping away sets it, Escape cancels). ● with something on the timeline asks first (`askRecord`, `showAsk` menu): New take (opens an empty one), Re-record this
  take/track (clears `kept`, undoable), and on phones Add a Track (greyed out, "Enable Multitrack in the settings", while that is off); each then waits for ● again.
  Phones (same @media query as the tab viewer, `MOBILE` in the script): takes in a ☰ drawer; panels: edit buttons
  (moved out of the timeline by `placeTools`), timeline (no ruler or trim handles, time above it), knobs and the |< ● ▶ bar at the
  bottom; round back-up and download buttons in the title row (download uses the format last chosen on desktop).
  Knob order: Highs, Lows, Reverb, Studio, then Noise, Volume, Stereo, Offset. Phones: one row of 5; with Multitrack
  on, rows of 4, one on show; a knob-sized control
  at the right (a pill with a segment per row, the one on show light grey; top half up, bottom half down, or a swipe up / down
  on it) changes row, round and round (`setKRow`, a CSS transform; knobs turn with an up / down drag).
  Settings (phones): gear button at the right of the play bar (mirrors the knob button; one panel open at a time).
  Multitrack switch (LS `multitrack`, off: no "+ Add Track" button; opening a take with tracks turns it
  on, and it can't be turned off while the open take has them, `hasTracks`),
  Knobs adjust This track / All tracks (LS `knobScope`; all = track 1's knobs for every track, `knobsOf`),
  Count-in (LS `countIn`, `bpm`): 4 clicks played while already recording, the take starts on the next beat (big 1-4 on
  screen). The clicks are found in the recording (`calibMeasure`) to measure that take's delay (saved as the calibration);
  not heard: the last calibration. With Count-in on, the Calibrate step isn't required.
  More tracks (phones only, a first try): "+ Add Track" under the timeline (Multitrack on) adds an empty track (a take with `parent`,
  listed in the take's `tracks`, not in the list); ● records into the open empty track while the others play along
  (lined up on stop: the others start at a scheduled audio-clock time, the worklet reports the frame of its first
  sample, and the browser's outputLatency + baseLatency + mic `getSettings().latency` are trimmed too; a toast says how much). Calibration: an empty track with others to play along to shows a
  Calibrate panel over its waveform, needed once per visit before ● works there (sessionStorage `jm-calib`): 5 clicks
  0.7 s apart straight to the output, the mic's first loud point after each (`calibMeasure`, median); the ms are kept
  (LS `calib`) and used instead of the reported latency. Skip (sessionStorage `jm-calib-skip`) records without it this visit, lined up by the
  last calibration or the reported latency.. Other tracks are strips (while recording: zoomed to the recording's view, scrolling with it, lined up as after stop, `laneLive`); long press on one opens it, long press on the open track's strip
  hides / shows its waveform. Condensed view (that waveform hidden, `condensed()`, body.condensed): every track is the same 48 px strip
  (34 px otherwise, CSS height transition, redrawn while it runs), drawn like the small strips (`stripCols`; the smooth `stripWave` outline is only for the strips while recording),
  all showing one stretch of time (`cz`, fits the
  longest track at first); one finger places / drags the playhead, two pinch and move (zoomed in, the playhead stays
  in the middle and a drag moves the tracks under it, as on the waveform), a long press opens that track;
  Split is off. With the knob panel open, a strip-sized gold bar (`#kbar`, `kbStep`; on the expanded track beside the strip under the waveform) at the right of the track the knobs adjust;
  a short swipe up / down moves it one track, or drag it onto any track, to adjust that one without opening it (`kTargetId`, `kTarget()`, `KT()`; reset when
  a track is opened; noise cleanup only runs for the open track). "Adjusting <track>" over the knob panel (long press: a toast on how to change it). A take / track with nothing recorded (the knobs' target): knobs greyed out, no bar,
  "<track> is empty" (`knobs-empty`). All tracks: faint
  bars on every track (`adj`), the bright one picks whose volume / stereo / offset the knobs show. The name at the top is the song's (root `name`) with that waveform hidden, else the open
  track's (`titleOf`; track 1's is the root's `trackName`, default "Track 1"); editing it renames that one. Delete on an empty track 2+ (no audio or all deleted) removes the track (`deleteTrack`: its card folds away) and opens the one above,
  in the condensed view if two or more tracks are left. With more than one track the waveform is a fifth shorter and a label over Play says what it plays:
  "Play Selected Track" (default) or, after a long press on Play, "Play All Tracks" (also while the open track's
  waveform is hidden). Playing all mixes them (each its own knobs, no noise cleanup); export is still the open track only.
  The sound panel starts hidden on phones: the knob button at the left of the play bar shows/hides it.
  The playhead stays centred on phones (`centerView`); the waveform moves under it, drawn as bars on a fixed time grid. Touch: drag scrolls (flick glides), long press or double-tap selects the clip (on a split: selects the split, gold handle, drag to move, Delete removes it), tap seeks,
  pinch zooms. Headless Chrome runs no requestAnimationFrame under --virtual-time-budget: stub it with setTimeout in tests. Drive connect/restore and the export menu are desktop-only.
  Headless Chrome won't go below ~500 px wide: check phone layouts in a 390 px iframe. Tested against a mocked Drive. Tested headless with
  `--use-fake-device-for-media-stream --use-fake-ui-for-media-stream`.

## Tab workflow

Folders (next to this repo, in `SPYDER\websites\music_website`):
- `tabs\<section>\*.pdf`: source PDFs. Put new PDFs here, never in `JM_Tabs`.
- `JM_Tabs\`: generated page images, plus a copy of each PDF (`<slug>.pdf`, opened by the viewer's PDF button).
  This is what gets uploaded to pCloud.

Steps for a new or changed PDF:
1. Run `data/generate_tabs.py`. It renders only changed PDFs, prunes removed ones, and writes `data/tabs.json`.
   A `<name>.play.json` next to a PDF is copied to `data/play/<folder>/<slug>.json` (the tab gets `"play"`).
   If it fails with `OSError: [Errno 22]` on a PNG, OneDrive had the file locked: run it again.
2. Tell Justin which folder to upload: usually `JM_Tabs\<section>` into pCloud Public Folder -> JM_Tabs, replacing the old one.
3. Push `data/tabs.json` and `data/play/` only if they changed (titles, paths, page counts; player files).

## Text tab -> PDF converter

`data/text_tab_to_pdf.py` (or drag .txt files onto `data/text_tab_to_pdf.bat`) turns a plain-text tab into
notation + TAB styled like Tony Rowden's tabs (verovio for engraving, headless Chrome for the PDF).

```
python data/text_tab_to_pdf.py "Artist – Title.txt" [-o out.pdf] [--artist ...] [--title ...]
    [--credit "arranged by Justin T Mulvey"] [--note "*Rhythms are approximations"]
    [--tuning "D A D G B E"] [--key G] [--frets auto|join|split] [--line-breaks "2,6"] [--bpm 110] [--mei]
```

Per-tab options live in `data/tab_settings.json`, keyed by the .txt name (case/curly quotes ignored); the script
applies them automatically (command-line options win). Add an entry per tab instead of remembering flags; put
tab-specific needs there, and add a converter feature (switched on by a setting if needed) rather than a separate script.
Before converting a new tab, look up who originally recorded/wrote the song and set `artist`, and set `title` to the
official title, spelling and capitals fixed. Tell Justin what you looked up so he can correct it.
`line-breaks: "text"` breaks lines where the text tab does; a line with fewer bars than most is padded with hidden
filler bars (removed from the SVG) so it ends early instead of stretching across the page.
`form: "Verse | Chorus | ..."` prints "Song order: ..." under the last line of music (the tab itself isn't expanded),
unless the road map below is set (it shows the order; `form` then only checks the player's playing order).
Justin may put the song order at the bottom of the text tab ("Intro | Verse | Verse", any number of lines after the last
staff): it is read as `form` (not printed as music).
Road map, so the PDF reads in playing order (bar numbers as the bars come in the text): `repeat: "1-15"` (repeat signs),
`segno`, `coda` (bars starting with 𝄋 / 𝄌; the coda's label becomes "𝄌 Outro"), `to-coda`, `ds-al-coda`, `fine`,
`ds-al-fine` (bars ending with "To Coda 𝄌" / "D.S. al Coda" / "Fine" / "D.S. al Fine", then a double or final bar),
`omit-bars: "22-25"` (text bars the road map makes redundant).
Work out the road map from the song order (Justin's, or the one in the text) and say which text bars it drops; note
it in the tab's `_road_map` setting. The converter prints whether the playing order matches.
These marks and the segno are laid out tiny by verovio and resized afterwards, so they don't make lines taller; a tab
that just spills onto another page is laid out again with less room between lines (`SPACING_SYSTEM`).
The PDF defaults to `<Artist> – <Title>.pdf` next to the .txt (`output` overrides, e.g. Big Rock Candy Mountain).
It also writes `<same name>.play.json` (`--no-play` skips it) for the viewer's player: the notes unrolled in playing
order (repeats once, D.S. without repeats, To Coda -> coda), ties held, slides glide, h/p and slurred notes softer,
dead notes muted, swing from the tempo line, "let ring" rings on, "rit./rall./poco a poco" slows to 70% by the end,
and each bar's box on the page (measured in headless Chrome). It prints whether the playing order matches `form`.
Save the .play.json next to the PDF in `music_website\tabs\...`; the box positions only fit images of that same PDF.

Text conventions it reads:
- A tempo first line (`BPM = 110`, `110 BPM`, `100 BPM Swing Time`): printed as "♩ = 110" (always the tempo first, then any words:
  "♩ = 100 Swing Time") at the top left, under the rhythm note (page 1 only).
- 16 dashes per 4/4 bar, one dash = a sixteenth. A clearly narrower first bar is a pickup (bar 0);
  other short bars, or a `2/4` written on the chord line, change the time signature, except a short last bar with
  one chord (`|-2--|`), which is held as a whole bar.
- Chord names on the line above a staff; any other text line (e.g. `Verse:`) is a section label.
  Text after two or more spaces on that line (`Outro:        poco a poco`) is an italic direction over the bar it sits above;
  if it ends in `:` (`Pre Verse:      Pre Bridge:`) it is another section label, on the bar line nearest it.
  A label that would hit a chord name is lifted a line above the chords. Every labelled line gets the same space above it
  (`LABEL_SPACE`, lines below shift down to make room). Empty bars at the very end are dropped.
- Ties and slurs are arcs on the chord line, `╭───╮` from the first note's column to the last's (a chord name may cover part of one).
  On each string with a note at both ends: same fret with nothing between = tie, else slur. Parentheses mean nothing.
- `3/5`, `5\3` or `1-/-3` on a string is a slide: a line between the note heads, and a slanted line between the fret
  numbers (its direction comes from the frets, so `3/5/3` goes up then down).
- `2h4` / `2p0`: hammer-on / pull-off, a slur on both staves. `x`: a dead note (x note head, "x" on the tab).
- Runs like `00`, `03` are separate notes; `10` is split or kept by `--frets` (auto: split if far from the hand position).

Originals Justin has arranged (all in `tab_settings.json`; save straight to `music_website\tabs\original_arrangements`,
then run the tab workflow): `Downloads\The White Stripes – We Are Going To Be Friends.txt`,
`Downloads\Big Rock Candy Mountain.txt`, and from the backup gist `Have you ever seen the rain.txt`, `I'm only sleeping.txt`.

A PDF open in a viewer can't be overwritten; the script says so. Ask Justin to close it rather than writing v2, v3 copies.

## Local testing

Serve the repo with `python -m http.server 8000 --bind 127.0.0.1` and open `http://127.0.0.1:8000/`.
Headless Chrome (`C:\Program Files\Google\Chrome\Application\chrome.exe --headless=new`) works for screenshots
and `--dump-dom` checks; put any temporary test page in the repo and delete it afterwards.
