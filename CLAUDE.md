# JM Photography site

Static GitHub Pages site (repo `jtmulvey-test/jtmulvey-test.github.io`), deployed from `main`.
Images live on pCloud, not in the repo: `https://filedn.com/lbA2Vsf4s7Fj5KoVfXs5UL4/` (folders `JM_Photos`, `JM_Tabs`).

## Rules

- Push only when Justin says so. When he does, commit straight to `main` and push.
- Never commit, paste or log a GitHub token (`ghp_` / `github_pat_`). Scan the diff for both before every commit.
  The tab editor's token lives only in the browser (its ⚙ dialog).
  The backup gist's ID is in `gist_id.txt` (gitignored, read-only access: the secret gist is readable without a token).
- Never modify source files in `music_website\tabs` except when asked to save a PDF there.
  Check with SHA-256 before and after when running anything that reads them.
- Python: use `C:\Users\Han Solo\.conda\envs\py312\python.exe` (has pymupdf, verovio).
  Anaconda's `C:\Users\Anaconda\python.exe` has PIL/numpy.

## Pages

- `index.html`, `gallery.*`, `mobile-gallery.*`, `collections.*`, `about.html`: photo site.
  Photo data: `data/generate_thumbnails.py` (reads `...\Pictures\photography\JM_Photos`) -> `data/collections.json`.
- `tabs.html`: tab viewer. Reads `data/tabs.json`, shows page images from pCloud `JM_Tabs/`.
  Sections follow `tabs.json` order; `original_arrangements` first, `additional_tabs` hidden until "Show all tabs".
  Folder labels: `FOLDER_NAMES` in `tabs.html`.
- `tab-editor.html`: text tab editor, saved in the browser's localStorage (per site address) and backed up to a Gist.
  Display-only toggle: Expanded view. A space in a staff line is a zero-time blank column.
  + Tie (Alt+T) draws `╭───╮` over the selected notes on the chord line (added if missing); same selection again removes it.
  Player card in the sidebar (Alt+P play/pause; loop selection, count-in, click, its own BPM): reads the tab like the PDF converter; nylon samples from
  gleitz.github.io/midi-js-soundfonts (3 soundfonts), synth fallback. Bass strings ring to the bar end.

## Tab workflow

Folders (next to this repo, in `SPYDER\websites\music_website`):
- `tabs\<section>\*.pdf`: source PDFs. Put new PDFs here, never in `JM_Tabs`.
- `JM_Tabs\`: generated page images, plus a copy of each PDF (`<slug>.pdf`, opened by the viewer's PDF button).
  This is what gets uploaded to pCloud.

Steps for a new or changed PDF:
1. Run `data/generate_tabs.py`. It renders only changed PDFs, prunes removed ones, and writes `data/tabs.json`.
   If it fails with `OSError: [Errno 22]` on a PNG, OneDrive had the file locked: run it again.
2. Tell Justin which folder to upload: usually `JM_Tabs\<section>` into pCloud Public Folder -> JM_Tabs, replacing the old one.
3. Push `data/tabs.json` only if it changed (it holds titles, paths and page counts).

## Text tab -> PDF converter

`data/text_tab_to_pdf.py` (or drag .txt files onto `data/text_tab_to_pdf.bat`) turns a plain-text tab into
notation + TAB styled like Tony Rowden's tabs (verovio for engraving, headless Chrome for the PDF).

```
python data/text_tab_to_pdf.py "Artist – Title.txt" [-o out.pdf] [--artist ...] [--title ...]
    [--credit "arranged by Justin T Mulvey"] [--note "*Rhythms are approximations"]
    [--tuning "D A D G B E"] [--key G] [--frets auto|join|split] [--line-breaks "2,6"] [--bpm 110] [--mei]
```

Before converting a tab, look up who originally recorded/wrote the song and pass it as `--artist`
(the .txt name often has no artist), and pass `--title` with the official title, spelling and capitals fixed
(e.g. `Have you ever seen the rain.txt` -> `--title "Have You Ever Seen the Rain" --artist "Creedence Clearwater Revival"`).
Name the PDF `<Artist> – <Title>.pdf`. Tell Justin what you looked up so he can correct it.

Text conventions it reads:
- `BPM = 110` as the first line: printed as "♩ = 110" at the top left, above the rhythm note (page 1 only).
- 16 dashes per 4/4 bar, one dash = a sixteenth. A clearly narrower first bar is a pickup (bar 0);
  other short bars, or a `2/4` written on the chord line, change the time signature.
- Chord names on the line above a staff; any other text line (e.g. `Verse:`) is a section label.
  Text after a wide gap on that line (`Outro:        poco a poco`) is an italic direction over the bar it sits above.
  A label that would hit a chord name is lifted a line above the chords. Every labelled line gets the same space above it
  (`LABEL_SPACE`, lines below shift down to make room). Empty bars at the very end are dropped.
- Ties and slurs are arcs on the chord line, `╭───╮` from the first note's column to the last's (a chord name may cover part of one).
  On each string with a note at both ends: same fret with nothing between = tie, else slur. Parentheses mean nothing.
- `3/5` or `5\3` on a string is a slide: a line between the note heads, and a slanted line between the fret numbers
  (its direction comes from the frets, so `3/5/3` goes up then down).
- Runs like `00`, `03` are separate notes; `10` is split or kept by `--frets` (auto: split if far from the hand position).

Originals Justin has arranged (save straight to `music_website\tabs\original_arrangements`, then run the tab workflow):
- `Downloads\The White Stripes – We Are Going To Be Friends.txt` with `--line-breaks 2`
- `Downloads\Big Rock Candy Mountain.txt` with `--artist "Harry McClintock (Haywire Mac)"`
- `Have you ever seen the rain.txt` (in the backup gist) with `--title "Have You Ever Seen the Rain" --artist "Creedence Clearwater Revival" --line-breaks "4,8,12,16,20,24,28"` (4 bars a line)

A PDF open in a viewer can't be overwritten; the script says so. Ask Justin to close it rather than writing v2, v3 copies.

## Local testing

Serve the repo with `python -m http.server 8000 --bind 127.0.0.1` and open `http://127.0.0.1:8000/`.
Headless Chrome (`C:\Program Files\Google\Chrome\Application\chrome.exe --headless=new`) works for screenshots
and `--dump-dom` checks; put any temporary test page in the repo and delete it afterwards.
