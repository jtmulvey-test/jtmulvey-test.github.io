"""Turn a plain-text guitar tab into a polished PDF: standard notation over TAB.

The page layout follows the classic printed-tab look (serif title, credits at
the top right, a notation staff bracketed with a TAB staff, measure numbers,
fret numbers without stems on the tab staff).

Input: the usual text tab, e.g.

    Verse:
      G                C
    E |----------------|----------------|
    B |3-1-0---3-------|----------------|
    G |--0---0---0-----|  ...
    D |----------------|
    A |----2-------2---|
    E |3-------3-------|

- six staff lines, high string first, any string names ("e|", "E |", "D|" ...)
- measures separated by "|"
- an optional chord line just above a staff (chord names placed over the beat)
- ties and slurs drawn on that line, from the first note's column to the last's:
      ╭───╮
  B |1-------1-------|      same fret, nothing between on that string: a tie,
                            otherwise a slur over the notes (on each string
                            with a note at both ends). A chord name may cover
                            part of an arc ("╭───G╮").
- any other text line ("Verse:", "Bridge") becomes a section label; text after
  a wide gap on it ("Outro:      poco a poco") is a direction over that bar
- "BPM = 110" as the first line: shown as "♩ = 110" at the top left
- "3/5", "5\\3" or "1-/-3" on a string: a slide (direction from the frets);
  "2h4" / "2p0": hammer-on / pull-off (a slur); "x": a dead note

Options for particular tabs can be kept in tab_settings.json next to this script.

Rhythm is read from the spacing: a measure is 4/4 and its width is divided
evenly, so in a 16-character measure each character is a sixteenth note.
A note lasts until the next note in the measure. The result is a readable
guess, not the recording; fix anything odd in the text and run it again.

Two-digit runs such as "10" are ambiguous ("fret 10" or "1 then 0"). With
--frets auto (default) a run is split into single frets when it is far from
the other frets in the measure (e.g. "3-10" around frets 0-3 is 3, 1, 0).
Use --frets join or --frets split to force one reading.

Usage:
    python data/text_tab_to_pdf.py "Artist - Title.txt"
    python data/text_tab_to_pdf.py tab.txt -o out.pdf --title "Song" --artist "Band"
    python data/text_tab_to_pdf.py tab.txt --tuning "D A D G B D" --key D

Needs: pip install verovio pymupdf
"""
import argparse
import bisect
import html as html_lib
import json
from collections import Counter
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

import pymupdf
import verovio


# ==========================
# Settings
# ==========================

PAGE_WIDTH = 2100        # verovio units (tenths of a mm): A4
PAGE_HEIGHT = 2970
# Page margins (tenths of a mm), printable on any printer. The header is lifted
# into the top margin (HEADER_LIFT), so the title ends up ~8 mm from the top
# edge, and verovio rarely fills a page to the bottom margin, so the music
# usually ends well clear of it. Top + bottom decides how many lines fit on a
# page (with 200, Have You Ever Seen the Rain fits 5 on page 1).
# The bracket at the left reaches ~2 mm into the side margin.
MARGIN_TOP = 150
MARGIN_BOTTOM = 50
MARGIN_SIDE = 150
SCALE = 36               # overall size of the music
MEASURE_WIDTH = 16       # sixteenths in a 4/4 measure

STANDARD_TUNING = "E A D G B E"   # low to high

NOTE_NAMES_SHARP = ["c", "c#", "d", "d#", "e", "f", "f#", "g", "g#", "a", "a#", "b"]
NOTE_NAMES_FLAT = ["c", "db", "d", "eb", "e", "f", "gb", "g", "ab", "a", "bb", "b"]
PITCH_CLASS = {n: i for i, n in enumerate(NOTE_NAMES_SHARP)}
PITCH_CLASS.update({n: i for i, n in enumerate(NOTE_NAMES_FLAT)})

# Major keys by number of sharps (+) / flats (-), and their tonic pitch class.
KEYS = {
    -6: 6, -5: 1, -4: 8, -3: 3, -2: 10, -1: 5, 0: 0,
    1: 7, 2: 2, 3: 9, 4: 4, 5: 11, 6: 6,
}
KEY_BY_NAME = {
    "Gb": -6, "Db": -5, "Ab": -4, "Eb": -3, "Bb": -2, "F": -1, "C": 0,
    "G": 1, "D": 2, "A": 3, "E": 4, "B": 5, "F#": 6,
}
# Letters that carry the key signature's sharp/flat, in order.
SHARP_ORDER = "fcgdaeb"
FLAT_ORDER = "beadgcf"

STAFF_LINE = re.compile(r"^\s*([A-Ga-g][#b]?)\s*\|(.*)$")
CHORD = re.compile(
    r"^[A-G][#b]?"
    r"(?:maj|min|m|dim|aug|sus|add|M)?\d*(?:sus\d|add\d+|[#b]\d+)*"
    r"(?:/[A-G][#b]?)?\*?$"
)


# ==========================
# Reading the text tab
# ==========================

METER = re.compile(r"^(\d+)/(\d+)$")   # a time signature written above a bar: "2/4"


ARC_CHARS = "╭─╮"


def is_chord_line(line):
    """Chord names, time signatures and arcs only (an arcs-only line counts)."""
    tokens = strip_arcs(line).split()
    return bool(line.strip()) and all(CHORD.match(t) or METER.match(t) for t in tokens)


def strip_arcs(line):
    return "".join(" " if ch in ARC_CHARS else ch for ch in line)


def arc_spans(line):
    """(first, last) columns of each arc on a chord line. A chord name covering
    an arc's start or end stands in for it ("G──╮", "╭───G")."""
    def word(i):
        return 0 <= i < len(line) and line[i] not in ARC_CHARS and not line[i].isspace()

    spans, start, name = [], None, None

    def close(end):
        nonlocal start, name
        if start is not None and end > start:
            spans.append((start, end))
        start, name = None, None

    for i in range(len(line) + 1):
        ch = line[i] if i < len(line) else ""
        if ch == "╭":
            if start is not None:
                close(i)
            start = i
        elif ch in ("─", "╮"):
            if start is None and word(i - 1):
                w = i - 1
                while word(w - 1):
                    w -= 1
                start = w
            if ch == "╮" and start is not None:
                close(i)
        elif word(i):
            if start is not None and not word(i - 1):
                name = i
        elif start is not None:
            close(name if name is not None and name > start else i - 1)
    return spans


def parse_text(text, n_strings):
    """Return a list of measures: {"strings": [high..low], "chords": [(col, name)], "label"}."""
    lines = text.replace("\t", "    ").splitlines()
    measures = []
    pending_label = None
    text_line = 0           # which staff block of the text a bar comes from
    pending_texts = []      # (column, text) directions from the label line
    i = 0

    while i < len(lines):
        block = lines[i:i + n_strings]

        if len(block) == n_strings and all(STAFF_LINE.match(l) for l in block):
            chord_line = lines[i - 1] if i > 0 and is_chord_line(lines[i - 1]) else ""
            first_bar = block[0].index("|")
            bodies = [STAFF_LINE.match(l).group(2).rstrip() for l in block]
            width = max(len(b) for b in bodies)
            bodies = [b.ljust(width, "-") for b in bodies]

            # Columns that are blank on every string take no time: drop them.
            keep = [c for c in range(width) if any(b[c] != " " for b in bodies)]

            # Arcs on the chord line become the "(" / ")" marks build_mei reads:
            # a tie is "(" just before its second note, a slur "(" before its
            # first; ")" goes right after the last note. (string, column, mark),
            # columns counted in kept columns.
            parens = []
            for a, b in arc_spans(chord_line):
                a, b = a - (first_bar + 1), b - (first_bar + 1)
                if a < 0:
                    continue
                for s, body in enumerate(bodies):
                    if not (0 <= b < len(body) and body[a].isdigit() and body[b].isdigit()):
                        continue
                    n1, n2 = a, b
                    while n2 - 1 > n1 and body[n2 - 1].isdigit():   # "╮" over the 0 of a "10"
                        n2 -= 1
                    run = lambda c: re.match(r"\d+", body[c:]).group()
                    between = re.search(r"\d", body[n1 + len(run(n1)):n2])
                    first = n2 if run(n1) == run(n2) and not between else n1
                    parens.append((bisect.bisect_left(keep, first), s, "("))
                    parens.append((bisect.bisect_left(keep, n2) + 1, s, ")"))
            parens.sort(key=lambda p: (p[0], p[2] == "("))
            bodies = ["".join(b[c] for c in keep) for b in bodies]

            # Measure boundaries from the first string's bar lines.
            parts = bodies[0].split("|")
            starts, pos = [], 0
            for part in parts:
                starts.append(pos)
                pos += len(part) + 1

            chords = []
            for m in re.finditer(r"\S+", strip_arcs(chord_line)):
                rel = m.start() - (first_bar + 1)
                rel = bisect.bisect_left(keep, rel) if rel >= 0 else rel   # after dropped columns
                chords.append((rel, m.group()))
            texts = []
            for col, words in pending_texts:
                rel = col - (first_bar + 1)
                texts.append((bisect.bisect_left(keep, rel) if rel >= 0 else 0, words))
            pending_texts = []
            # "Pre Verse:        Pre Bridge:": later text ending in ":" is another
            # section label, for the bar whose start it is nearest.
            mid_labels = {min(range(len(starts)), key=lambda j: abs(starts[j] - rel)): words.rstrip(":").strip()
                          for rel, words in texts if words.endswith(":")}
            texts = [(rel, words) for rel, words in texts if not words.endswith(":")]

            for k, part in enumerate(parts):
                if not part.strip("- "):
                    if k == len(parts) - 1:
                        continue          # trailing "|" with nothing after it
                start, end = starts[k], starts[k] + len(part)
                strings = [b[start:end] for b in bodies]
                if not any(ch.isdigit() for s in strings for ch in s) and k == len(parts) - 1:
                    continue
                m_chords = [(max(0, rel - start), name) for rel, name in chords
                            if start - 1 <= rel < end and not METER.match(name)]
                # A time signature belongs to the bar whose start it is nearest
                # (it is often written a little before the bar line).
                meters = [METER.match(name).groups() for rel, name in chords
                          if METER.match(name)
                          and min(range(len(starts)), key=lambda j: abs(starts[j] - rel)) == k]
                measures.append({
                    "strings": strings,
                    "line": text_line,
                    # a paren on the bar line itself belongs to the bar before it
                    "parens": [(s, c - start, ch) for c, s, ch in parens if start <= c <= end],
                    "chords": m_chords,
                    "texts": [(max(0, rel - start), words) for rel, words in texts
                              if start - 1 <= rel < end or (k == 0 and rel < start)],
                    "meter": tuple(map(int, meters[0])) if meters else None,
                    "label": mid_labels.get(k) or pending_label,
                })
                pending_label = None

            text_line += 1
            i += n_strings
            continue

        raw = strip_arcs(lines[i]).rstrip()
        line = raw.strip()
        if line and not is_chord_line(line) and not set(line) <= set("-|= "):
            # "Outro:        poco a poco": text after a wide gap is a direction
            # over the bar it is written above (or a label, if it ends in ":"),
            # the first text the section label.
            # (words one space apart belong together; two or more spaces separate)
            parts = [(m.start(), m.group()) for m in re.finditer(r"\S+(?: \S+)*", raw)]
            if pending_label and not any(w.endswith(":") for _, w in parts):
                # a line under a section label ("Outro:" / "poco a poco   let ring"):
                # directions, over the bars they are written above
                pending_texts += parts
            else:
                label = parts[0][1].rstrip(":").strip()
                pending_label = label or None
                pending_texts = parts[1:]
        i += 1

    return measures


def read_frets(strings, mode):
    """Return {column: [(string_index, fret)]} for one measure (string 0 = highest).
    A dead note "x" comes back as fret DEAD."""
    runs = []
    for s, text in enumerate(strings):
        for m in re.finditer(r"\d+|[xX]", text):
            runs.append((s, m.start(), m.group()))

    # Fretted single-digit notes show where the hand is; open strings and
    # other multi-digit runs say nothing about the position.
    position = [int(r) for _, _, r in runs if len(r) == 1 and r.isdigit() and r != "0"]
    events = {}

    for s, col, run in runs:
        if not run.isdigit():
            events.setdefault(col, []).append((s, DEAD))
            continue
        split = False
        if len(run) > 1:
            if mode == "split" or run.startswith("0"):
                split = True                 # "00", "03": no fret starts with 0
            elif mode == "auto":
                value = int(run)
                far = bool(position) and abs(value - statistics.median(position)) > 5
                split = value > 24 or far

        if split:
            for k, ch in enumerate(run):
                events.setdefault(col + k, []).append((s, int(ch)))
        else:
            events.setdefault(col, []).append((s, int(run)))

    return events


# ==========================
# Rhythm
# ==========================

def fits(value, start):
    """Whether a note of `value` sixteenths may start at `start` (keeps beats readable)."""
    if value == 16:
        return start == 0
    if value == 12:
        return start in (0, 4)
    if value == 8:
        return start % 8 == 0
    if value == 6:
        return start % 8 in (0, 2)
    if value == 4:
        return start % 4 == 0
    if value == 3:
        return start % 4 in (0, 1)
    if value == 2:
        return start % 2 == 0
    return True


DURATIONS = {16: ("1", 0), 12: ("2", 1), 8: ("2", 0), 6: ("4", 1),
             4: ("4", 0), 3: ("8", 1), 2: ("8", 0), 1: ("16", 0)}


def split_duration(start, length):
    """Break a length (in sixteenths) into notatable pieces: [(start, value)]."""
    pieces = []
    while length > 0:
        for value in (16, 12, 8, 6, 4, 3, 2, 1):
            if value <= length and fits(value, start):
                pieces.append((start, value))
                start += value
                length -= value
                break
    return pieces


# ==========================
# Pitch spelling
# ==========================

def guess_key(measures):
    """Major key (as sharps/flats count) that best fits the chord roots."""
    roots = []
    for m in measures:
        for _, name in m["chords"]:
            root = name[0].lower() + (name[1] if len(name) > 1 and name[1] in "#b" else "")
            if root in PITCH_CLASS:
                roots.append(PITCH_CLASS[root])
    if not roots:
        return 0

    best = None
    for sig, tonic in KEYS.items():
        scale = {(tonic + i) % 12 for i in (0, 2, 4, 5, 7, 9, 11)}
        score = sum(r in scale for r in roots) * 10
        score += 5 * (roots[0] == tonic) + 5 * (roots[-1] == tonic)
        score -= abs(sig)
        if best is None or score > best[0]:
            best = (score, sig)
    return best[1]


def key_accidentals(sig):
    if sig > 0:
        return {letter: "s" for letter in SHARP_ORDER[:sig]}
    return {letter: "f" for letter in FLAT_ORDER[:-sig]}


def spell(midi, sig):
    """Return (letter, accidental 's'/'f'/'', octave) for a MIDI note in this key."""
    names = NOTE_NAMES_FLAT if sig < 0 else NOTE_NAMES_SHARP
    name = names[midi % 12]
    octave = midi // 12 - 1
    letter = name[0]
    acc = {"#": "s", "b": "f"}.get(name[1:], "")
    return letter, acc, octave


# ==========================
# MEI (the score format verovio engraves)
# ==========================

def beam(items, new_id):
    """Join notes shorter than a quarter that fall inside the same beat under one beam."""
    out, group, group_beat = [], [], None

    def flush():
        if len(group) > 1:
            out.append(f'<beam xml:id="{new_id()}">{"".join(group)}</beam>')
        else:
            out.extend(group)
        group.clear()

    for start, value, is_note, xml in items:
        beat = start // 4
        beamable = is_note and value < 4 and (start + value - 1) // 4 == beat
        if beamable and (not group or beat == group_beat):
            group.append(xml)
            group_beat = beat
            continue
        flush()
        if beamable:
            group.append(xml)
            group_beat = beat
        else:
            out.append(xml)
    flush()
    return "".join(out)


def meter_change(count, unit, new_id):
    """A time-signature change, shown on the notation staff only."""
    return (f'<scoreDef xml:id="{new_id()}" meter.count="{count}" meter.unit="{unit}">'
            f'<staffGrp><staffDef n="1"/><staffDef n="2">'
            f'<meterSig count="{count}" unit="{unit}" visible="false"/></staffDef></staffGrp></scoreDef>')


class Ids:
    def __init__(self):
        self.n = 0

    def __call__(self, prefix="e"):
        self.n += 1
        return f"{prefix}{self.n}"


def build_mei(measures, title, artist, credit, tuning_midi, sig, frets_mode, line_breaks=(), road=None):
    """road: repeat signs and jumps, keyed by the bars' numbers in the text ("src"):
    {"repeat_start": set, "repeat_end": set, "segno": set, "to_coda": set,
     "ds_al_coda": set, "coda": set, "fine": set, "ds_al_fine": set}."""
    road = road or {}
    new_id = Ids()
    n_strings = len(tuning_midi)
    key_acc = key_accidentals(sig)
    keysig = f"{sig}s" if sig > 0 else f"{-sig}f" if sig < 0 else "0"

    courses = "".join(
        f'<course n="{n_strings - i}" pname="{spell(m, 0)[0]}"'
        f'{" accid=" + chr(34) + spell(m, 0)[1] + chr(34) if spell(m, 0)[1] else ""}'
        f' oct="{spell(m, 0)[2]}"/>'
        for i, m in enumerate(tuning_midi)
    )

    out = []
    previous_chord = None
    last_head = {}   # string -> (note id, midi, bar) of the last note sounded on it
    ties = {}        # bar -> <tie>/<slur> elements starting in it (MEI wants them there)
    groups = {}      # string -> open "(...)" group: {"prev": last_head, "notes": [...]}
    play_note = {}   # first notation head id -> its note in PLAY_BARS (for the player)

    def handle_paren(s, ch):
        if ch == "(":
            groups[s] = {"prev": last_head.get(s), "notes": []}
            return
        group = groups.pop(s, None)
        if not group or not group["notes"]:
            return
        notes = group["notes"]          # (first head id, tab note id, midi, bar)
        if len(notes) == 1:             # "(5)": tie from the note before
            head_id, tab_id, midi, _ = notes[0]
            TIED_TAB_NOTES.add(tab_id)
            prev = group["prev"]
            if prev and prev[1] == midi:
                play_note[head_id]["tie"] = True
                ties.setdefault(prev[2], []).append(
                    f'<tie xml:id="{new_id()}" startid="#{prev[0]}" endid="#{head_id}"/>')
        else:                           # "(1310)": slur over the notes
            (h1, t1, _, bar), (h2, t2, _, _) = notes[0], notes[-1]
            for h, *_ in notes[1:]:
                play_note[h]["legato"] = True
            tab_slur = new_id()
            TAB_SLURS[tab_slur] = t1       # re-centred on its first note by rowden_style
            ties.setdefault(bar, []).append(
                f'<slur xml:id="{new_id()}" startid="#{h1}" endid="#{h2}" curvedir="above"/>'
                f'<slur xml:id="{tab_slur}" startid="#{t1}" endid="#{t2}" curvedir="above"/>')

    # Bar lengths. Most bars are 4/4 and share one text width; a bar written
    # clearly narrower (e.g. 8 dashes among 16-dash bars) is a shorter bar,
    # unless a time signature like "2/4" above it says exactly what it is.
    widths = [max(len(s) for s in m["strings"]) for m in measures]
    typical = Counter(w for w in widths if w).most_common(1)[0][0] if any(widths) else MEASURE_WIDTH

    def bar_length(m, width):
        if m.get("meter"):
            count, unit = m["meter"]
            return max(1, min(MEASURE_WIDTH, count * MEASURE_WIDTH // unit))
        if width and width <= typical * 0.8:
            return max(4, round(width * MEASURE_WIDTH / typical / 4) * 4)
        return MEASURE_WIDTH

    shown_meter = (4, 4)
    shown_number = 0
    line_count = Counter(m["line"] for m in measures)          # bars on each text line
    usual_line = Counter(line_count.values()).most_common(1)[0][0]

    for number, m in enumerate(measures, start=1):
        strings = m["strings"]
        width = max(len(s) for s in strings) or MEASURE_WIDTH
        bar_len = bar_length(m, width)
        # A short first bar with no time signature is a pickup: bar 0, no new
        # time signature. A short last bar with one chord ("|-2--|") is a final
        # chord, held for a whole bar. Any other short bar changes the time signature.
        pickup = number == 1 and bar_len < MEASURE_WIDTH and not m.get("meter")
        final_hold = (number == len(measures) > 1 and bar_len < MEASURE_WIDTH and not m.get("meter")
                      and len(read_frets(strings, frets_mode)) == 1)
        if final_hold:
            bar_len = MEASURE_WIDTH
        if not pickup:
            shown_number += 1
            meter = (bar_len // 4, 4) if bar_len % 4 == 0 else (bar_len, 16)
            if meter != shown_meter:
                out.append(meter_change(*meter, new_id))
                shown_meter = meter
        raw = read_frets(strings, frets_mode)
        # Dead notes ("x"): an x note head at the open string's pitch, "x" on the tab.
        dead = {(s, col) for col, notes in raw.items() for s, f in notes if f == DEAD}
        raw = {col: [(s, 0 if f == DEAD else f) for s, f in notes] for col, notes in raw.items()}

        # Map text columns to sixteenths.
        events = {}
        first_col = min(raw) if raw else 0
        for col, notes in raw.items():
            if final_hold:   # from its first note, at the usual bar's spacing
                t = min(bar_len - 1, round((col - first_col) * MEASURE_WIDTH / typical))
            else:
                t = min(bar_len - 1, round(col * bar_len / width))
            events.setdefault(t, [])
            for s, f in notes:
                if all(s != s2 for s2, *_ in events[t]):
                    events[t].append((s, f, col))
        controls = []
        bar_id = new_id("m")
        play_bar = {"id": bar_id, "n": 0 if pickup else shown_number, "src": m.get("src"), "len": bar_len, "label": m["label"], "notes": [],
                    "texts": [(min(bar_len - 1, round(col * bar_len / width)), words) for col, words in m.get("texts", [])]}
        PLAY_BARS.append(play_bar)
        parens = list(m.get("parens", []))   # (string, column, "(" or ")"), in column order

        def parens_up_to(s, col):
            """Handle this string's parens at or before col (before its note at col)."""
            for item in [x for x in parens if x[0] == s and x[1] <= col]:
                parens.remove(item)
                handle_paren(s, item[2])

        onsets = sorted(events)
        notation, tab = [], []
        note_at = {}   # (string, text column) -> (first notation head id, tab note id, fret)
        shown = {}   # accidentals already shown in this measure: (letter, octave) -> acc

        if not onsets:
            notation.append((0, MEASURE_WIDTH, False, f'<mRest xml:id="{new_id()}"/>'))
            tab.append(f'<mSpace xml:id="{new_id()}"/>')
        elif onsets[0] > 0:
            for start, value in split_duration(0, onsets[0]):
                dur, dots = DURATIONS[value]
                d = f' dots="{dots}"' if dots else ""
                notation.append((start, value, False, f'<rest xml:id="{new_id()}" dur="{dur}"{d}/>'))
                tab.append(f'<space xml:id="{new_id()}" dur="{dur}"{d}/>')

        for k, t in enumerate(onsets):
            end = onsets[k + 1] if k + 1 < len(onsets) else bar_len
            pieces = split_duration(t, end - t)
            notes = sorted(events[t], key=lambda sf: -(tuning_midi[n_strings - 1 - sf[0]] + sf[1]))

            tab_ids = {}
            for s, fret, col in notes:
                parens_up_to(s, col)
                tab_ids[s] = new_id()

            for p, (start, value) in enumerate(pieces):
                dur, dots = DURATIONS[value]
                d = f' dots="{dots}"' if dots else ""
                tie = ""
                if len(pieces) > 1:
                    tie = ' tie="i"' if p == 0 else ' tie="t"' if p == len(pieces) - 1 else ' tie="m"'

                heads = []
                for s, fret, col in notes:
                    midi = tuning_midi[n_strings - 1 - s] + fret
                    head_id = new_id()
                    if p == 0:
                        note_at[(s, col)] = (head_id, tab_ids[s], fret)
                        play_note[head_id] = {"t": t, "s": s, "midi": midi, "dead": (s, col) in dead}
                        play_bar["notes"].append(play_note[head_id])
                    if p == 0 and s in groups:
                        groups[s]["notes"].append((head_id, tab_ids[s], midi, number))
                    if p == len(pieces) - 1:
                        last_head[s] = (head_id, midi, number)
                    letter, acc, octave = spell(midi, sig)
                    written_oct = octave   # sounding pitch; the octave-down treble clef handles display
                    wanted = acc or "n"
                    in_key = key_acc.get(letter, "n")
                    current = shown.get((letter, written_oct), in_key)
                    attr = ""
                    if p == 0 and wanted != current:
                        attr = f' accid="{acc or "n"}"'
                        shown[(letter, written_oct)] = wanted
                    elif acc:
                        attr = f' accid.ges="{acc}"'
                    if (s, col) in dead:
                        attr += ' head.shape="x"'
                        DEAD_TAB_NOTES.add(tab_ids[s])
                    heads.append(
                        f'<note xml:id="{head_id}" pname="{letter}" oct="{written_oct}"{attr}{tie}/>'
                    )

                if len(heads) == 1:
                    notation.append((start, value, True, heads[0].replace("<note ", f'<note dur="{dur}"{d} ', 1)))
                else:
                    notation.append((start, value, True, f'<chord xml:id="{new_id()}" dur="{dur}"{d}>{"".join(heads)}</chord>'))

                if p == 0:
                    tab_heads = ""
                    for s, fret, col in notes:
                        tab_heads += f'<note xml:id="{tab_ids[s]}" tab.course="{s + 1}" tab.fret="{fret}"/>'
                    tab.append(f'<tabGrp xml:id="{new_id()}" dur="{dur}"{d}>{tab_heads}</tabGrp>')
                else:
                    tab.append(f'<space xml:id="{new_id()}" dur="{dur}"{d}/>')

        for s, _, ch in parens:          # parens after this bar's last note
            handle_paren(s, ch)

        # Slides: "3/5", "5\3" or "1-/-3" on a string is a straight line between
        # the two notes, on the notation staff and on the tab. Hammer-ons and
        # pull-offs, "2h4" / "2p0", are slurs on both.
        def note_pair(s, text, mark):
            i = mark.start()             # just after the first note's last digit
            run_start = i - 1
            while run_start > 0 and text[run_start - 1].isdigit():
                run_start -= 1
            return (note_at.get((s, i - 1)) or note_at.get((s, run_start)),
                    note_at.get((s, mark.end())))

        for s, text in enumerate(strings):
            for mark in re.finditer(r"(?<=\d)[hHpP](?=\d)", text):
                a, b = note_pair(s, text, mark)
                if a and b:
                    play_note[b[0]]["legato"] = True
                    tab_slur = new_id()
                    TAB_SLURS[tab_slur] = a[1]
                    controls.append(f'<slur xml:id="{new_id()}" startid="#{a[0]}" endid="#{b[0]}" curvedir="above"/>'
                                    f'<slur xml:id="{tab_slur}" startid="#{a[1]}" endid="#{b[1]}" curvedir="above"/>')
            for mark in re.finditer(r"(?<=\d)-?[/\\]-?(?=\d)", text):
                a, b = note_pair(s, text, mark)
                if a and b:
                    play_note[b[0]]["slide"] = True
                    tab_gliss = new_id()
                    # up or down by the frets ("3/5/3" goes up, then down)
                    TAB_SLIDES[tab_gliss] = (1 if b[2] > a[2] else -1 if b[2] < a[2]
                                             else 1 if "/" in mark.group() else -1, a[1], b[1])
                    controls.append(f'<gliss xml:id="{new_id()}" staff="1" startid="#{a[0]}" endid="#{b[0]}" lform="solid"/>'
                                    f'<gliss xml:id="{tab_gliss}" staff="2" startid="#{a[1]}" endid="#{b[1]}" lform="solid"/>')

        # Road map: segno / coda signs at the start of a bar, "To Coda" and
        # "D.S. al Coda" at its end (right-aligned there by rowden_style).
        src = m.get("src")
        if src in road.get("segno", ()):
            # as text, laid out tiny like the end marks below, so it doesn't stack up over the
            # bar's label and chord name and make the line taller
            segno_id = new_id()
            TINY_MARKS.add(segno_id)
            SEGNOS.add(segno_id)
            controls.append(f'<repeatMark xml:id="{segno_id}" staff="1" tstamp="0" func="segno">'
                            f'<rend fontsize="{END_MARK_LAYOUT}%"><symbol glyph.auth="smufl" glyph.num="U+E047"/></rend></repeatMark>')
        for key, func, words in (("to_coda", "coda", 'To Coda <symbol glyph.auth="smufl" glyph.num="U+E048"/>'),
                                 ("ds_al_coda", "dalSegno", "D.S. al Coda"),
                                 ("fine", "fine", "Fine"),
                                 ("ds_al_fine", "dalSegno", "D.S. al Fine")):
            if src in road.get(key, ()):
                mark_id = new_id()
                END_MARKS.add(mark_id)
                TINY_MARKS.add(mark_id)
                # placed at the bar's start (text past the bar line would make
                # verovio push the bar to the next line) and laid out tiny (or it
                # would clash with the chord name there and make the line taller);
                # moved and sized by rowden_style
                controls.append(f'<repeatMark xml:id="{mark_id}" staff="1" tstamp="1" func="{func}">'
                                f'<rend fontsize="{END_MARK_LAYOUT}%">{words}</rend></repeatMark>')

        for col, name in m["chords"]:
            if name == previous_chord and col == 0 and not m["label"]:
                continue
            previous_chord = name
            beat = 1 + min(bar_len - 1, round(col * bar_len / width)) / 4
            harm_id = new_id()
            if beat == 1:
                beat = 0      # chord from the start of the bar: centred over the bar line
                BARLINE_HARMS.add(harm_id)
            controls.append(
                f'<harm xml:id="{harm_id}" staff="1" tstamp="{beat:g}" place="above">{escape(name)}</harm>'
            )
        for col, words in m.get("texts", []):
            beat = 1 + min(bar_len - 1, round(col * bar_len / width)) / 4
            controls.append(
                f'<dir xml:id="{new_id()}" staff="1" tstamp="{beat:g}" place="above">'
                f'<rend fontstyle="italic">{escape(words)}</rend></dir>'
            )
        # Section label after the chord names, so verovio stacks it above them.
        # The coda starts with the coda sign: "𝄌 Outro" (or "𝄌 Coda").
        label = escape(m["label"]) if m["label"] else ""
        if src in road.get("coda", ()):
            label = '<symbol glyph.auth="smufl" glyph.num="U+E048"/> ' + (label or "Coda")
        if label:
            controls.append(
                f'<reh xml:id="{new_id()}" staff="1" tstamp="1" place="above">'
                f'<rend fontweight="bold" fontstyle="normal">{label}</rend></reh>'
            )

        # Repeat barlines; a double bar after "D.S. al Coda", "D.S. al Fine" and "Fine" (the
        # final bar line on the last bar).
        bar_lines = ' left="rptstart"' if src in road.get("repeat_start", ()) else ""
        if src in road.get("repeat_end", ()):
            bar_lines += ' right="rptend"'
        elif any(src in road.get(k, ()) for k in ("ds_al_coda", "ds_al_fine", "fine")):
            bar_lines += ' right="end"' if number == len(measures) else ' right="dbl"'
        out.append(
            f'<measure xml:id="{bar_id}" n="{0 if pickup else shown_number}"'
            f'{" metcon=" + chr(34) + "false" + chr(34) if pickup else ""}'
            f'{bar_lines}>'
            # verovio numbers the first bar of every line but the first; number
            # bar 1 too (after a pickup, that's the second bar).
            f'{"<mNum>1</mNum>" if not pickup and shown_number == 1 else ""}'
            f'<staff n="1"><layer n="1">{beam(notation, new_id)}</layer></staff>'
            f'<staff n="2"><layer n="1">{"".join(tab)}</layer></staff>'
            f'{"".join(controls)}\0TIES{number}\0</measure>'
        )
        if line_breaks == "text":
            # Lines as in the text tab. A line with fewer bars than most gets
            # hidden filler bars, so its bars keep a normal width instead of
            # stretching across the page; rowden_style removes the filler.
            line_end = number == len(measures) or measures[number]["line"] != m["line"]
            if line_end:
                for _ in range(max(0, usual_line - line_count[m["line"]])):
                    out.append(f'<measure xml:id="{new_id("pad")}" right="invis">'
                               f'<staff n="1"><layer n="1">{PAD_SPACE * 8}</layer></staff>'
                               f'<staff n="2"><layer n="1">{PAD_SPACE * 8}</layer></staff></measure>')
                if number < len(measures):
                    out.append(f'<sb xml:id="{new_id()}"/>')
        elif not pickup and shown_number in line_breaks and number < len(measures):
            out.append(f'<sb xml:id="{new_id()}"/>')

    body = re.sub(r"\0TIES(\d+)\0", lambda t: "".join(ties.get(int(t.group(1)), [])), "".join(out))

    resp = ""
    if artist:
        resp += f'<composer>{escape(artist)}</composer>'
    if credit:
        # verovio's header ignores <arranger>, so the credit is a second line
        # in the composer slot (top right, under the artist).
        resp += f'<composer>{escape(credit)}</composer>'

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<mei xmlns="http://www.music-encoding.org/ns/mei" meiversion="5.0">
<meiHead><fileDesc><titleStmt><title>{escape(title)}</title>
{resp}</titleStmt><pubStmt/></fileDesc></meiHead>
<music><body><mdiv><score>
<scoreDef meter.count="4" meter.unit="4" keysig="{keysig}">
<staffGrp symbol="bracket" bar.thru="true">
<staffDef n="1" lines="5" clef.shape="G" clef.line="2" clef.dis="8" clef.dis.place="below"/>
<staffDef n="2" lines="{n_strings}" notationtype="tab.guitar" clef.shape="TAB" clef.line="{n_strings - 1}">
<meterSig count="4" unit="4" visible="false"/>
<tuning>{courses}</tuning></staffDef>
</staffGrp></scoreDef>
<section>{body}</section>
</score></mdiv></body></music></mei>"""


# ==========================
# Engraving and PDF
# ==========================

CHROME_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
]


def find_browser():
    for path in CHROME_PATHS:
        if Path(path).exists():
            return path
    for name in ("chrome", "google-chrome", "chromium", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit("Chrome or Edge is needed to print the PDF, and neither was found.")


def fix_mojibake(text):
    """The verovio Python package on Windows returns some UTF-8 text decoded as
    cp1252, e.g. the dashes around page numbers arrive as "\u00e2\u20ac\u201c".
    Re-decode each such run."""
    def redo(match):
        try:
            return match.group().encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return match.group()
    return re.sub("[\u00c2-\u00ef][\u0080-\u00bf\u0152-\u2122]{1,2}", redo, text)


CHORD_GAP = 220          # space between the highest note/beam/slur and the chord names (SVG units)
LABEL_GAP = 70           # space between the chord/label row and the bar number below it
LABEL_SPACE = 840        # from the bottom string of a line to the baseline of a section label below it
# lowest a line's bottom string may sit (SVG units, measured inside the margins),
# leaving room for the fret numbers that hang below it
PAGE_BOTTOM = (PAGE_HEIGHT - MARGIN_TOP - MARGIN_BOTTOM) * 10 - 150
LABEL_LIFT = 1.15       # on a line with a section label, the row sits 15% further above the staff
CHAR_WIDTH = 250         # rough width of one bold character of a chord name / label (SVG units)
CHORD_SIDE = 60          # extra room checked either side of a chord name
GLYPH_WIDTH = 300        # rough width of a note head or other glyph (SVG units)
TAB_NUMBER_SCALE = 1.15  # fret-number size relative to verovio's default
STAFF_LINES = re.compile(
    r'(class="staff">\s*)((?:<path d="M-?\d+ -?\d+ L-?\d+ -?\d+" stroke-width="\d+" />\s*)+)')
LINE_SEGMENT = re.compile(r'<path d="M(-?\d+) (-?\d+) L(-?\d+) -?\d+" stroke-width="(\d+)" />')


def solid_staff_lines(match):
    """Verovio cuts a gap in each tab line around every fret number. Rowden's tabs
    run the lines straight through the numbers, so join the pieces of each line."""
    lines = {}
    for x1, y, x2, width in LINE_SEGMENT.findall(match.group(2)):
        start, end, _ = lines.get(y, (int(x1), int(x2), width))
        lines[y] = (min(start, int(x1)), max(end, int(x2)), width)
    joined = "".join(f'<path d="M{a} {y} L{b} {y}" stroke-width="{w}" />\n'
                     for y, (a, b, w) in lines.items())
    return match.group(1) + joined


def text_groups(chunk, cls):
    """(start, end) spans of the <g class=cls> groups holding text in chunk."""
    return [(m.start(), chunk.index("</g>", m.end()) + 4)
            for m in re.finditer(rf'<g id="[^"]+" class="{cls}">', chunk)]


def path_lines(d):
    """Polylines [(x, y), ...] along an SVG path (absolute M/L/C/H/V),
    sampling curves so a slur counts by its real shape, not its control points."""
    lines, cur, x, y = [], [], 0.0, 0.0
    for cmd, args in re.findall(r"([MLCHVmlchvZz])([^MLCHVmlchvZz]*)", d):
        nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", args)]
        if cmd == "M" and len(nums) >= 2:
            if len(cur) > 1:
                lines.append(cur)
            x, y = nums[0], nums[1]
            cur = [(x, y)]
            nums = nums[2:]
            cmd = "L"
        if cmd == "L":
            for i in range(0, len(nums) - 1, 2):
                x, y = nums[i], nums[i + 1]
                cur.append((x, y))
        elif cmd == "C":
            for i in range(0, len(nums) - 5, 6):
                x1, y1, x2, y2, x3, y3 = nums[i:i + 6]
                for k in range(1, 21):
                    t = k / 20
                    a, b, c, e = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t ** 2, t ** 3
                    cur.append((a * x + b * x1 + c * x2 + e * x3, a * y + b * y1 + c * y2 + e * y3))
                x, y = x3, y3
        elif cmd == "H":
            for n in nums:
                x = n
                cur.append((x, y))
        elif cmd == "V":
            for n in nums:
                y = n
                cur.append((x, y))
    if len(cur) > 1:
        lines.append(cur)
    return lines


def top_between(lines, lo, hi):
    """Highest (smallest) y of any polyline where it passes over x in [lo, hi]."""
    best = None
    for line in lines:
        for (x1, y1), (x2, y2) in zip(line, line[1:]):
            a, b = max(lo, min(x1, x2)), min(hi, max(x1, x2))
            if a > b:
                continue
            if x1 == x2:
                y = min(y1, y2)
            else:
                ya = y1 + (y2 - y1) * (a - x1) / (x2 - x1)
                yb = y1 + (y2 - y1) * (b - x1) / (x2 - x1)
                y = min(ya, yb)
            best = y if best is None else min(best, y)
    return best


def even_label_space(svg):
    """Give every line that starts with a section label the same room above it.
    Verovio spaces the lines before chord_rows lifts the labels, so some labels
    end up crowding the line above. Move each such line (and the ones after it
    on the page) so its label sits LABEL_SPACE below the line above's bottom string."""
    parts = re.split(r'(?=<g id="[^"]+" class="system">)', svg)
    if len(parts) < 3:
        return svg
    bottoms, labels = [], []
    for part in parts[1:]:
        strings = [int(y) for y in re.findall(r'<path d="M-?\d+ (-?\d+) L-?\d+ \1" stroke-width', part)]
        reh = re.search(r'class="reh">\s*<text [^>]*?\by="(-?\d+)"', part)
        bottoms.append(max(strings) if strings else None)
        labels.append(int(reh.group(1)) if reh else None)
    shifts, total = [0], 0
    for k in range(1, len(bottoms)):
        if labels[k] is not None and bottoms[k - 1] is not None:
            total += LABEL_SPACE - (labels[k] - bottoms[k - 1])
        shifts.append(total)
    # Keep the last line on the page (it may reach a little into the bottom margin).
    room = PAGE_BOTTOM - (bottoms[-1] or 0)
    if shifts[-1] > max(room, 0):
        scale = max(room, 0) / shifts[-1]
        shifts = [round(s * scale) for s in shifts]
    out = [parts[0]]
    for part, dy in zip(parts[1:], shifts):
        if dy:
            part = part.replace('class="system">', f'class="system" transform="translate(0, {dy})">', 1)
        out.append(part)
    return "".join(out)


def chord_rows(svg):
    """Put each line's chord names and section labels in one row, as low as
    it can go: just clear of the notes, stems, beams and slurs under each
    name (verovio places them one by one and can't see what rowden_style
    moved). Labels start at the line's left edge; a line with a label keeps
    the row clear of the bar number too."""
    out = []
    for system in re.split(r'(?=<g id="[^"]+" class="system">)', svg):
        # Directions ("poco a poco") and "To Coda" etc. share the chord names' row; the
        # segno stays where verovio put it, just above the staff at its bar's start.
        harms = sorted(text_groups(system, "harm") + text_groups(system, "dir")
                       + [g for g in text_groups(system, "repeatMark") if "<text" in system[g[0]:g[1]]
                          and re.match(r'<g id="([^"]+)"', system[g[0]:]).group(1) not in SEGNOS])
        labels = text_groups(system, "reh")
        if not harms and not labels:
            out.append(system)
            continue
        skip = sorted(harms + labels)
        drawn = "".join(system[a:b] for a, b in
                        zip([0] + [e for _, e in skip], [s for s, _ in skip] + [len(system)]))
        # Everything drawn on the line, as polylines: paths, beams, glyphs
        # (a glyph as a short line from its origin, about a notehead wide).
        lines = []
        for d in re.findall(r'\bd="([^"]+)"', drawn):
            lines += path_lines(d)
        for pts in re.findall(r'\bpoints="([^"]+)"', drawn):
            nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", pts)]
            poly = list(zip(nums[0::2], nums[1::2]))
            lines.append(poly + poly[:1])
        for gx, gy in re.findall(r'<use [^>]*translate\((-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)', drawn):
            lines.append([(float(gx), float(gy)), (float(gx) + GLYPH_WIDTH, float(gy))])
        # Bar numbers are text, so add each as a line across its top.
        for attrs, size, num in re.findall(
                r'class="mNum[^"]*">\s*<text ([^>]*)>\s*<tspan[^>]*>\s*<tspan font-size="(\d+)px">([^<]*)<', system):
            nx = re.search(r'\bx="(-?\d+)"', attrs)
            ny = re.search(r'\by="(-?\d+)"', attrs)
            if ny:
                cx, w = float(nx.group(1)) if nx else 0.0, 0.55 * int(size) * len(num)
                top = float(ny.group(1)) - 0.72 * int(size)
                lines.append([(cx - w / 2, top), (cx + w / 2, top)])
        staff_top = min(float(y) for y in re.findall(r'class="staff">\s*<path d="M-?\d+ (-?\d+)', system))

        def span(group):
            x = int(re.search(r'\bx="(-?\d+)"', group).group(1))
            width = CHAR_WIDTH * len("".join(re.findall(r'<tspan font-size="[^"]+">([^<]*)<', group)))
            lo = (x - width / 2 if 'text-anchor="middle"' in group
                  else x - width if 'text-anchor="end"' in group else x)
            return lo - CHORD_SIDE, lo + width + CHORD_SIDE

        # Labels start at the line's left edge: the bracket.
        bracket = re.search(r'class="grpSym">\s*<use [^>]*translate\((-?\d+(?:\.\d+)?),', system)
        label_x = round(float(bracket.group(1))) if bracket else None
        bars = [m.start() for m in re.finditer(r'<g id="[^"]+" class="measure">', system)]

        def place_label(group, pos):
            bar = bisect.bisect_right(bars, pos) - 1
            staff = re.search(r'class="staff">\s*<path d="M(-?\d+) ', system[bars[bar]:]) if bar >= 0 else None
            x = label_x if bar == 0 and label_x is not None else int(staff.group(1)) + 40 if staff else None
            if x is None:
                return group
            group = re.sub(r'\btext-anchor="[^"]*"\s*', "", group)
            return re.sub(r'\bx="-?\d+"', f'x="{x}"', group, count=1)

        placed_labels = {(a, b): place_label(system[a:b], a) for a, b in labels}
        tops = [staff_top]
        for group in [system[a:b] for a, b in harms] + list(placed_labels.values()):
            top = top_between(lines, *span(group))
            if top is not None:
                tops.append(top)
        row = min(tops) - CHORD_GAP
        if labels:
            # Clear of the bar number (verovio puts it 308 units over the top
            # staff line, in 324px type) and the clef, and a bit higher still;
            # the same height on every line that has a section label.
            clear = staff_top - 308 - 0.72 * 324 - LABEL_GAP
            row = min(row, staff_top - (staff_top - clear) * LABEL_LIFT)
        row = round(row)
        # A label that would run into a chord name goes one line above the chords.
        label_row = row
        harm_spans = [span(system[a:b]) for a, b in harms]
        for group in placed_labels.values():
            lo, hi = span(group)
            if any(lo < h2 and h1 < hi for h1, h2 in harm_spans):
                size = int((re.findall(r'font-size="(\d+)px"', group) or ["400"])[-1])
                label_row = row - round(size * 1.15)
                break

        def set_y(group, y=row):
            return re.sub(r'(<text [^>]*?\by=")-?\d+(")', rf"\g<1>{y}\g<2>", group, count=1)

        edits = {(a, b): set_y(system[a:b]) for a, b in harms}
        # Directions that run into the next one ("poco a poco" + "let ring"
        # over one bar) move left to end just before it.
        dirs = sorted((span(edits[k]), k) for k in edits if 'class="dir"' in edits[k])
        for (span_a, key_a), (span_b, _) in zip(dirs, dirs[1:]):
            overlap = round(span_a[1] - span_b[0])
            if overlap > 0:
                edits[key_a] = re.sub(r'\bx="(-?\d+)"', lambda x: f'x="{int(x.group(1)) - overlap}"',
                                      edits[key_a], count=1)
        edits.update({k: set_y(v, label_row) for k, v in placed_labels.items()})
        pieces, last = [], 0
        for (a, b) in sorted(edits):
            pieces += [system[last:a], edits[(a, b)]]
            last = b
        out.append("".join(pieces) + system[last:])
    return "".join(out)


def remove_groups(svg, start_pattern):
    """Delete every <g> element whose opening tag matches start_pattern, with all it holds."""
    while True:
        m = re.search(start_pattern, svg)
        if not m:
            return svg
        depth, pos = 0, None
        for tag in re.finditer(r"<g\b[^>]*>|</g>", svg[m.start():]):
            if tag.group() == "</g>":
                depth -= 1
            elif not tag.group().endswith("/>"):   # <g .../> opens and closes at once
                depth += 1
            if depth == 0:
                pos = m.start() + tag.end()
                break
        if pos is None:
            return svg                   # unbalanced: leave it rather than loop
        svg = svg[:m.start()] + svg[pos:]


def add_song_order(svg):
    """"Song order: Verse | Chorus | ..." (from --form) under the last line of music."""
    if not SONG_ORDER[0]:
        return svg
    systems = list(re.finditer(r'<g id="[^"]+" class="system"[^>]*>', svg))
    if not systems:
        return svg
    last = systems[-1]
    shift = re.search(r'translate\(0, (-?\d+)\)', last.group())
    strings = [int(y) for y in re.findall(r'<path d="M-?\d+ (-?\d+) L-?\d+ \1" stroke-width', svg[last.start():])]
    if not strings:
        return svg
    y = max(strings) + (int(shift.group(1)) if shift else 0) + SONG_ORDER_GAP
    size = 405
    # Wrap between sections, about as many characters as fit across the page.
    per_line = int((PAGE_WIDTH - 2 * MARGIN_SIDE) * 10 / (size * 0.47))
    parts = [p.strip() for p in SONG_ORDER[0].split("|") if p.strip()]
    rows, row = [], "Song order: "
    for k, part in enumerate(parts):
        piece = part + (" | " if k < len(parts) - 1 else "")
        if len(row) + len(piece) > per_line and row.strip():
            rows.append(row.rstrip())
            row = ""
        row += piece
    rows.append(row.rstrip())
    text = ""
    for k, line in enumerate(rows):
        line = escape(line)
        if k == 0:
            line = line.replace("Song order:", '<tspan font-weight="bold">Song order:</tspan>', 1)
        text += (f'<text font-size="0px"><tspan x="0" y="{y + k * round(size * 1.3)}" text-anchor="start">'
                 f'<tspan font-size="{size}px">{line}</tspan></tspan></text>')
    return svg[:last.start()] + text + svg[last.start():]


def rowden_style(svg, first_page=True):
    """Restyle verovio's SVG to look like Tony Rowden's tabs."""
    svg = remove_groups(svg, r'<g id="pad\d+" class="measure"')
    # "To Coda" / "D.S. al Coda": move them to end at their bar's closing bar line.
    for mark_id in END_MARKS:
        mark = re.search(rf'<g id="{mark_id}" class="repeatMark">\s*<text ([^>]*)>', svg)
        if not mark:
            continue
        bar_start = svg.rfind('class="measure"', 0, mark.start())
        bar_end = svg.find('class="measure"', mark.end())
        bar_x = [int(x) for x in re.findall(r'class="barLine">\s*<path d="M(-?\d+) ',
                                            svg[bar_start:bar_end if bar_end > 0 else len(svg)])]
        if not bar_x:
            continue
        attrs = re.sub(r'\s*text-anchor="[^"]*"', "", mark.group(1))
        attrs = re.sub(r'\bx="-?\d+"', f'x="{max(bar_x) - END_MARK_GAP}"', attrs, count=1)
        svg = svg[:mark.start(1)] + 'text-anchor="end" ' + attrs + svg[mark.end(1):]
    # Marks laid out tiny: back to full size (the font sizes in their groups, scaled up).
    for mark_id in TINY_MARKS:
        start = svg.find(f'<g id="{mark_id}" class="repeatMark">')
        if start < 0:
            continue
        end = svg.find("</g>", start)
        group = re.sub(r'font-size="(\d+)px"', lambda f: f'font-size="{round(int(f.group(1)) * 100 / END_MARK_LAYOUT)}px"',
                       svg[start:end])
        svg = svg[:start] + group + svg[end:]
    svg = STAFF_LINES.sub(solid_staff_lines, svg)
    # Repeat dots on the tab: verovio puts three big dots in the middle spaces;
    # printed tabs have two, in the 2nd and 4th spaces, about notation size.
    # Drawn as circles, centred from the bar line's top and bottom (the tab's
    # outer lines).
    def tab_repeat_dots(m):
        top, bottom = int(m.group(2)), int(m.group(3))
        space = (bottom - top) / 5
        x, scale = int(m.group(5)), float(m.group(6))
        cx = round(x + DOT_WIDTH * scale / 2)
        return m.group(1) + "".join(f'<circle cx="{cx}" cy="{round(top + k * space)}" r="{TAB_DOT_RADIUS}" />'
                                    for k in (1.5, 3.5))
    svg = re.sub(r'(<path d="M-?\d+ (-?\d+) L-?\d+ (-?\d+)" stroke-width="\d+" />\s*)'
                 r'(<use xlink:href="#E044[^"]*" transform="translate\((-?\d+), -?\d+\) scale\(([\d.]+), [\d.]+\)" />\s*)'
                 r'(?:<use xlink:href="#E044[^"]*" transform="[^"]*" />\s*){2}',
                 tab_repeat_dots, svg)
    # Verovio draws a tab slur about half a fret number to the right of its
    # notes. Slide it back so it starts right over the centre of its first note.
    for slur_id, note_id in TAB_SLURS.items():
        note = re.search(rf'<g id="{note_id}" class="note">\s*<text [^>]*\bx="(-?\d+)"', svg)
        slur = re.search(rf'<g id="{slur_id}" class="slur"[^>]*>\s*<path d="M(-?\d+),', svg)
        if note and slur:
            dx = int(note.group(1)) - int(slur.group(1))
            svg = svg.replace(f'<g id="{slur_id}" class="slur"',
                              f'<g id="{slur_id}" class="slur" transform="translate({dx}, 0)"', 1)
    # Tied notes keep their parentheses on the tab: "(5)".
    svg = re.sub(r'(<g id="([^"]+)" class="note">\s*<text [^>]*>\s*<tspan [^>]*>)(\d+)(</tspan>)',
                 lambda m: m.group(1) + ("x" if m.group(2) in DEAD_TAB_NOTES
                                         else f"({m.group(3)})" if m.group(2) in TIED_TAB_NOTES
                                         else m.group(3)) + m.group(4), svg)
    # Fret numbers: bold Arial (on the tab staff a note is drawn as text, while a
    # note on the notation staff is a glyph, so this only touches the tab).
    # A little larger than verovio's default, moved down by half the extra digit
    # height (Arial digits are ~0.72 em tall) so they stay centred on the line.
    def fret_number(m):
        x, y, size = m.group(2), int(m.group(3)), int(m.group(5))
        bigger = round(size * TAB_NUMBER_SCALE)
        y += round((bigger - size) * 0.72 / 2)
        return (f'{m.group(1)}font-family="Arial, Helvetica, sans-serif" font-weight="bold" '
                f'x="{x}" y="{y}"{m.group(4)}<tspan font-size="{bigger}px">')
    svg = re.sub(r'(class="note">\s*<text )x="(-?\d+)" y="(-?\d+)"([^>]*>\s*)'
                 r'<tspan font-size="(\d+)px">', fret_number, svg)
    # Verovio draws a slide on the tab as a flat dash between the numbers, which
    # reads like a minus sign. Draw it slanted, rising for a slide up.
    def fret_box(note_id):
        """(centre x, half width) of a tab note's fret number."""
        n = re.search(rf'<g id="{note_id}" class="note">\s*<text [^>]*\bx="(-?\d+)"[^>]*>\s*'
                      rf'<tspan font-size="(\d+)px">\(?(\d+)', svg)
        return (int(n.group(1)), 0.28 * int(n.group(2)) * len(n.group(3))) if n else None

    def slide(m):
        gid, x1, y, x2 = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))
        direction, start, end = TAB_SLIDES[gid]
        lo, hi = min(x1, x2), max(x1, x2)
        a, b = fret_box(start), fret_box(end)
        if a and b and b[0] - b[1] - (a[0] + a[1]) > 2 * SLIDE_GAP + 60:
            # in the gap between the two numbers, a little clear of each
            lo, hi = round(a[0] + a[1] + SLIDE_GAP), round(b[0] - b[1] - SLIDE_GAP)
        if hi - lo > SLIDE_MAX:          # a wide gap ("1-/-3"): keep the slant, centred
            mid = (lo + hi) // 2
            lo, hi = mid - SLIDE_MAX // 2, mid + SLIDE_MAX // 2
        rise = SLIDE_RISE * direction
        return (f'<g id="{gid}" class="gliss">\n<path d="M{lo} {y + rise} L{hi} {y - rise}" '
                f'stroke-width="30" stroke-linecap="round" />')
    if TAB_SLIDES:
        ids = "|".join(map(re.escape, TAB_SLIDES))
        svg = re.sub(rf'<g id="({ids})" class="gliss">\s*<path d="M(-?\d+) (-?\d+) L(-?\d+) -?\d+"[^>]*/>',
                     slide, svg)
    # Chord names in bold, like the section labels. Verovio puts a chord at
    # the start of a bar just right of the bar line (half its width, 13 units),
    # left-aligned; centre those on the bar line instead.
    # In the first bar of a line there is no bar line on the left, so such a
    # chord goes centred over the bar's first note (its tab number) instead.
    over_note = {}
    for system in re.split(r'(?=<g id="[^"]+" class="system">)', svg):
        bars = list(re.finditer(r'<g id="[^"]+" class="measure">', system))
        if not bars:
            continue
        first = system[bars[0].start():bars[1].start() if len(bars) > 1 else len(system)]
        note = re.search(r'class="note">\s*<text [^>]*\bx="(-?\d+)"', first)
        for harm in re.findall(r'<g id="([^"]+)" class="harm">', first):
            if harm in BARLINE_HARMS and note:
                over_note[harm] = int(note.group(1))

    def chord_name(m):
        attrs = m.group(3)
        if m.group(2) in over_note:
            attrs = re.sub(r'\bx="(-?\d+)"', f'x="{over_note[m.group(2)]}"', attrs, 1)
            attrs = 'text-anchor="middle" ' + attrs
        elif m.group(2) in BARLINE_HARMS:
            attrs = re.sub(r'\bx="(-?\d+)"', lambda x: f'x="{int(x.group(1)) - 13}"', attrs, 1)
            attrs = 'text-anchor="middle" ' + attrs
        return f'{m.group(1)}<text font-weight="bold" {attrs}'
    svg = re.sub(r'(<g id="([^"]+)" class="harm">\s*)<text ([^>]*)', chord_name, svg)
    svg = chord_rows(svg)
    svg = even_label_space(svg)
    # At the top left, level with the last line of the credits on the right
    # (where Tony Rowden's tabs have his web address): the tempo ("♩ = 110",
    # from a "BPM = 110" line), with the rhythm note one line above it.
    if first_page and (HEADER_NOTE[0] or TEMPO[0]):
        head = re.search(r'<g id="[^"]+" class="pgHead[^"]*">.*?</g>', svg, re.S)
        if head:
            ys = [int(y) for y in re.findall(r'text-anchor="end"[^>]*|y="(\d+)" text-anchor="end"', head.group(0)) if y]
            ys = ys or [int(y) for y in re.findall(r'\by="(\d+)"', head.group(0))]
            size = (re.findall(r'text-anchor="end">\s*<tspan[^>]*>\s*<tspan font-size="(\d+)px"', head.group(0)) or ["405"])[-1]
            y = max(ys)
            lines = []
            if TEMPO[0]:
                lines.append((y, f'<tspan font-family="\'Segoe UI Symbol\', \'DejaVu Sans\', serif">'
                                 f'\u2669</tspan> = {TEMPO[0]}'))
                if TEMPO_TEXT[0]:   # "♩ = 100 Swing Time": the tempo first, then the words
                    ly, body = lines[-1]
                    lines[-1] = (ly, body + " " + escape(TEMPO_TEXT[0]))
                y -= round(int(size) * 1.3)
            if HEADER_NOTE[0]:
                lines.append((y, escape(HEADER_NOTE[0])))
            note = "".join(f'<text font-size="0px"><tspan x="0" y="{ly}" text-anchor="start">'
                           f'<tspan font-size="{size}px">{body}</tspan></tspan></text>' for ly, body in lines)
            svg = svg[:head.end() - 4] + note + svg[head.end() - 4:]
    # Lift the header a little so the first line's chord names and section
    # label have room below the credits and note; further if a label lifted
    # over the chord names on the first line would still touch them.
    lift = HEADER_LIFT
    head = re.search(r'<g id="[^"]+" class="pgHead[^"]*">.*?</g>', svg, re.S)
    systems = [m.start() for m in re.finditer(r'<g id="[^"]+" class="system"', svg)]
    reh = re.search(r'class="reh">\s*<text [^>]*?\by="(-?\d+)"', svg)
    if first_page and head and reh and (len(systems) < 2 or reh.start() < systems[1]):
        sizes = [int(s) for s in re.findall(r'font-size="(\d+)px"', head.group(0))] or [405]
        bottom = max(int(y) for y in re.findall(r'\by="(-?\d+)"', head.group(0))) + 0.3 * sizes[-1]
        label_top = int(reh.group(1)) - 0.8 * sizes[-1]
        lift = max(lift, round(bottom + LABEL_GAP - label_top))
    svg = re.sub(r'(<g id="[^"]+" class="pgHead[^"]*")', rf'\1 transform="translate(0, -{lift})"', svg, count=1)
    return svg.replace('font-family="Times, serif"',
                       'font-family="\'Times New Roman\', Times, serif"', 1)


SPACING_SYSTEM = (6, 4, 2)   # verovio's room between lines: the usual, then tighter ones to try


def engrave(mei):
    """Lay the score out on A4 pages; return one SVG string per page."""
    verovio.enableLog(verovio.LOG_ERROR)   # skip harmless layout warnings
    tk = verovio.toolkit()
    tk.setOptions({
        "pageWidth": PAGE_WIDTH,
        "pageHeight": PAGE_HEIGHT,
        "pageMarginTop": MARGIN_TOP,
        "pageMarginBottom": MARGIN_BOTTOM,
        "pageMarginLeft": MARGIN_SIDE,
        "pageMarginRight": MARGIN_SIDE,
        "scale": SCALE,
        "header": "auto",
        "footer": "none",
        # "smart" lays lines out like "auto" but also honours the <sb/> line
        # breaks from --line-breaks, however short the line before them is.
        "breaks": "smart",
        "breaksSmartSb": 0,
        "spacingSystem": SPACING_SYSTEM[0],
        "minLastJustification": 0,
        "spacingStaff": 8,
        "svgViewBox": True,
        "adjustPageHeight": False,
    })
    if not tk.loadData(mei):
        raise SystemExit("verovio could not read the generated score:\n" + tk.getLog())
    # A tab that only just spills onto another page (a sign or label making a line a little
    # taller): lay it out with less room between lines and keep that if it saves a page
    # (even_label_space spaces the labelled lines out again afterwards).
    for tighter in SPACING_SYSTEM[1:]:
        if tk.getPageCount() == 1:
            break
        tk2 = verovio.toolkit()
        tk2.setOptions(dict(tk.getOptions(), spacingSystem=tighter))
        tk2.loadData(mei)
        if tk2.getPageCount() < tk.getPageCount():
            tk = tk2
    pages = []
    for n in range(1, tk.getPageCount() + 1):
        svg = rowden_style(fix_mojibake(tk.renderToSVG(n)), n == 1)
        if n == tk.getPageCount():
            svg = add_song_order(svg)
        # Every page reuses one document id in its glyph ids; make them unique
        # so pages placed in one HTML file don't pick up each other's parts.
        doc_id = re.search(r'<svg[^>]*\bid="([^"]+)"', svg).group(1)
        pages.append(svg.replace(doc_id, f"{doc_id}p{n}"))
    return pages


# Run in the page by bar_boxes: each bar's box (its staff lines, notation staff to tab) as
# fractions of its page, written into <pre id="boxes"> for --dump-dom to hand back.
BOX_SCRIPT = """<script>
const out = {};
document.querySelectorAll(".page").forEach((pg, i) => {
  const R = pg.getBoundingClientRect();
  pg.querySelectorAll("g.measure").forEach(m => {
    let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
    m.querySelectorAll("g.staff > path").forEach(p => {
      const r = p.getBoundingClientRect();
      x0 = Math.min(x0, r.left); y0 = Math.min(y0, r.top); x1 = Math.max(x1, r.right); y1 = Math.max(y1, r.bottom);
    });
    // the first bar of a line: start after its clefs, key and time signature
    m.querySelectorAll("g.clef, g.keySig, g.meterSig").forEach(g => {
      x0 = Math.max(x0, g.getBoundingClientRect().right + 3);
    });
    if (x1 > x0) out[m.id] = [i + 1, ...[(x0 - R.left) / R.width, (y0 - R.top) / R.height,
                                         (x1 - x0) / R.width, (y1 - y0) / R.height].map(v => +v.toFixed(4))];
  });
});
document.getElementById("boxes").textContent = JSON.stringify(out);
</script>"""


def bar_boxes(html, tmp):
    """{measure id: [page, x, y, width, height]} (fractions of the page), measured by the browser."""
    html_file = Path(tmp) / "boxes.html"
    html_file.write_bytes(html.replace("</body>", "<pre id='boxes'></pre>" + BOX_SCRIPT + "</body>")
                          .encode("ascii", "xmlcharrefreplace"))
    done = subprocess.run(
        [find_browser(), "--headless=new", "--disable-gpu", f"--user-data-dir={Path(tmp) / 'profile'}",
         "--dump-dom", html_file.as_uri()],
        check=True, capture_output=True, timeout=120)
    found = re.search(r"<pre id=\"boxes\">(.*?)</pre>", done.stdout.decode("utf-8", "replace"), re.S)
    return json.loads(html_lib.unescape(found.group(1))) if found and found.group(1) else {}


def render_pdf(mei, pdf_path, boxes=None):
    """Engrave the score and print it to a PDF with headless Chrome/Edge. With a dict
    for boxes, also fill it with each bar's place on its page (see bar_boxes)."""
    pages = engrave(mei)
    html = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'><style>"
        "@page { size: A4; margin: 0 }"
        "html, body { margin: 0 }"
        ".page { width: 210mm; height: 297mm; page-break-after: always; overflow: hidden }"
        ".page:last-child { page-break-after: auto }"
        ".page svg { width: 100%; height: 100% }"
        "</style></head><body>"
        + "".join(f"<div class='page'>{svg}</div>" for svg in pages)
        + "</body></html>"
    )

    with tempfile.TemporaryDirectory() as tmp:
        if boxes is not None:
            boxes.update(bar_boxes(html, tmp))
        html_file = Path(tmp) / "score.html"
        # ASCII with character references, so no encoding guesswork.
        html_file.write_bytes(html.encode("ascii", "xmlcharrefreplace"))
        out = Path(tmp) / "score.pdf"
        subprocess.run(
            [
                find_browser(), "--headless=new", "--disable-gpu",
                f"--user-data-dir={Path(tmp) / 'profile'}",
                "--no-pdf-header-footer", "--print-to-pdf-no-header",
                f"--print-to-pdf={out}", html_file.as_uri(),
            ],
            check=True, capture_output=True, timeout=120,
        )
        if not out.exists():
            raise SystemExit("The browser did not produce a PDF.")

        # Re-save with title metadata and compression.
        with pymupdf.open(out) as doc:
            doc.set_metadata({"title": TITLE_FOR_METADATA[0], "creator": "text_tab_to_pdf.py"})
            data = doc.tobytes(garbage=4, deflate=True)
    try:
        Path(pdf_path).write_bytes(data)
    except PermissionError:
        raise SystemExit(f"Can't write {pdf_path}: it is probably open in a PDF viewer. "
                         "Close it and run again, or pick another name with -o.")

    return len(pages)


# ==========================
# Play file (for the tab viewer's player)
# ==========================

PLAY_BARS = []           # build_mei: one per printed bar: {"id", "src", "len", "label", "texts", "notes"}
PLAY_END = 8             # sixteenths the last notes ring after the final bar
RIT = re.compile(r"\b(rit|ritard|ritardando|rall|rallentando|decel|decelerando|poco a poco)\b", re.I)
RIT_END = 0.7            # a ritardando slows to this share of the tempo by the end of the song
LET_RING = re.compile(r"\blet ring\b", re.I)


def playing_order(bars, road):
    """Printed bar indexes in the order they are played: repeats taken once, the D.S. back to
    the segno (repeats not taken again), then "To Coda" jumping to the coda, or "Fine" the end."""
    by_src = {b["src"]: k for k, b in enumerate(bars)}
    def first(srcs, default=0):
        found = sorted(by_src[s] for s in srcs if s in by_src)
        return found[0] if found else default
    starts = sorted(by_src[s] for s in road.get("repeat_start", ()) if s in by_src)
    order, repeated, jumped, k = [], set(), False, 0
    while k < len(bars) and len(order) < 10 * len(bars):
        order.append(k)
        src = bars[k]["src"]
        if jumped and src in road.get("fine", ()):
            break                                   # D.S. al Fine: the end
        if jumped and src in road.get("to_coda", ()):
            k = first(road.get("coda", ()), k + 1)
        elif not jumped and src in road.get("repeat_end", ()) and k not in repeated:
            repeated.add(k)
            k = max([s for s in starts if s <= k], default=0)
        elif not jumped and (src in road.get("ds_al_coda", ()) or src in road.get("ds_al_fine", ())):
            jumped = True
            k = first(road.get("segno", ()), 0)
        else:
            k += 1
    return order


def play_data(bars, road, boxes, tempo, swing, n_strings, form=""):
    """The tab in playing order, for the viewer's player. Times are in sixteenths from the
    start: notes [start, end, midi, volume, glides?] (glides: [[time, semitones up]], for
    slides), "dead" notes a short muted pluck; "order": [printed bar, start, length]; "bars":
    each printed bar's [page, x, y, width, height] on the page images (fractions);
    "numbers": the printed bar numbers."""
    order = playing_order(bars, road)
    seq, at = [], 0
    timeline = []            # every note at its place in the song
    rit = None
    ring_from = None         # "let ring": notes ring until their string plays again
    for k in order:
        b = bars[k]
        seq.append([k, at, b["len"]])
        for t, words in b["texts"]:
            if RIT.search(words):
                rit = at + t
            if LET_RING.search(words) and ring_from is None:
                ring_from = at + t
        onsets = sorted({n["t"] for n in b["notes"]})
        for n in b["notes"]:
            bass = n["s"] >= n_strings - 3
            later = [o for o in onsets if o > n["t"] and
                     (not bass or any(x["t"] == o and x["s"] >= n_strings - 3 for x in b["notes"]))]
            # Bass strings ring to the bar's end unless another bass note comes; the top
            # strings until the next note (as the tab editor's player plays them).
            timeline.append(dict(n, at=at + n["t"], end=at + (later[0] if later else b["len"])))
        at += b["len"]
    total = at

    timeline.sort(key=lambda n: (n["at"], -n["midi"]))
    sounding, notes = {}, []           # string -> the note ringing on it
    for n in timeline:
        if ring_from is not None and n["at"] >= ring_from:
            n["end"] = total + PLAY_END
        prev = sounding.get(n["s"])
        if prev is not None:
            prev["end"] = min(prev["end"], n["at"])     # a string sounds one note at a time
        if prev is not None and n.get("tie") and not n["dead"]:
            prev["end"] = n["end"]                      # tie: the note before rings on
            continue
        if prev is not None and n.get("slide") and not n["dead"] and not prev["dead"]:
            # Slide: the note before glides to the new pitch, which is then played (softer).
            prev.setdefault("glides", []).append([n["at"], n["midi"] - prev["midi"]])
        if n["dead"]:
            n["end"] = n["at"] + 0.5
        vel = 0.9 if n["s"] >= n_strings - 3 else 0.75
        if n.get("legato"):
            vel *= 0.6                                  # hammer-on, pull-off, slurred note
        elif n.get("slide"):
            vel *= 0.75                                 # the note a slide arrives on
        n["vel"] = vel * (0.7 if n["dead"] else 1)
        notes.append(n)
        sounding[n["s"]] = n
    last = max((n["at"] for n in notes), default=0)
    for n in notes:                                     # the final chord rings on a little
        if n["end"] >= total - 1e-9 or n["at"] == last:
            n["end"] = max(n["end"], total + PLAY_END) if not n["dead"] else n["end"]

    def row(n):
        r = [round(n["at"], 3), round(n["end"], 3), n["midi"], round(n["vel"], 2)]
        if n.get("glides"):
            r.append([[round(g, 3), d] for g, d in n["glides"]])
        if n["dead"]:
            r += [] if len(r) == 5 else [[]]
            r.append(1)                                 # a dead note
        return r

    # Check the playing order against the song order, if one is given.
    if form:
        norm = lambda x: re.sub(r"[^a-z0-9]+", " ", x.lower()).strip()
        played = [norm(bars[k]["label"]) for k in order if bars[k]["label"]]
        wanted = [norm(x) for x in form.split("|") if x.strip()]
        if played == wanted:
            print("Player: playing order matches the song order.")
        else:
            print("Player: playing order differs from the song order:\n  played: "
                  + " | ".join(played) + "\n  form:   " + " | ".join(wanted))

    return {
        "tempo": tempo or 100,
        "swing": bool(swing),
        "total": total,
        "end": total + PLAY_END,
        "rit": [rit, total, RIT_END] if rit is not None else None,
        "bars": [boxes.get(b["id"]) for b in bars],
        "numbers": [b["n"] for b in bars],           # printed bar numbers
        "order": seq,
        "notes": [row(n) for n in notes],
    }


TITLE_FOR_METADATA = [""]
HEADER_LIFT = 300        # how far the header block is raised (SVG units)
HEADER_NOTE = ["*Rhythms are approximations"]   # top left, set by --note
TEMPO = [None]           # quarter notes per minute, from a "BPM = 110" line or --bpm
TEMPO_TEXT = [""]        # words with the tempo ("Swing" from "100 BPM Swing"), printed after it
# "BPM = 110", "Tempo: 110", "110 BPM", "100 BPM Swing Time": the number, then any words.
TEMPO_LINE = re.compile(r"^\s*(?:(?:BPM|tempo)\s*[=:]?\s*(\d+)(?:\s*bpm)?|(\d+)\s*bpm)\b[\s,.;:-]*(.*?)\s*$", re.I)
TIED_TAB_NOTES = set()   # ids of tab notes written "(5)" in the text
TAB_DOT_RADIUS = 40      # repeat dots on the tab (about the notation staff's dots)
DOT_WIDTH = 100          # width of verovio's repeat-dot glyph at scale 1 (SVG units)
END_MARKS = set()        # ids of repeat marks ending at their bar line ("D.S. al Coda")
END_MARK_GAP = 60        # between such a mark and the bar line
END_MARK_LAYOUT = 10     # such marks (and the segno) are laid out at this % of their size, then scaled back
TINY_MARKS = set()       # ids of the marks laid out that way
SEGNOS = set()           # ids of segno signs
SONG_ORDER = [""]        # "Verse | Chorus | ...", from --form
SONG_ORDER_GAP = 1100    # from the last line's bottom string down to the song order's baseline
PAD_SPACE = '<space dur="8"/>'   # what a hidden filler bar holds (8 of these: one 4/4 bar)
DEAD = "x"               # read_frets' fret for a dead note
DEAD_TAB_NOTES = set()   # ids of tab notes shown as "x"
TAB_SLURS = {}           # tab slur id -> id of the tab note it starts on
TAB_SLIDES = {}          # tab slide (gliss) id -> (1 up / -1 down, start tab note id, end tab note id)
SLIDE_RISE = 70          # half the height of a slide line on the tab (SVG units)
SLIDE_GAP = 45           # space between a slide line and the fret numbers at its ends
SLIDE_MAX = 260          # longest a slide line gets (SVG units), so it stays slanted
BARLINE_HARMS = set()    # chord names centred on the bar line that starts their bar


# ==========================
# Main
# ==========================

def title_from_filename(stem):
    for sep in (" – ", " — ", " - "):
        if sep in stem:
            artist, title = stem.split(sep, 1)
            return title.strip(), artist.strip()
    return stem.replace("_", " ").strip(), ""


def bar_ranges(text):
    """"1-15, 18-21" -> [(1, 15), (18, 21)]; a single "13" is (13, 13)."""
    ranges = []
    for part in str(text).replace(" ", "").split(","):
        if part:
            a, _, b = part.partition("-")
            ranges.append((int(a), int(b or a)))
    return ranges


def bar_numbers(text):
    return {n for a, b in bar_ranges(text) for n in range(a, b + 1)}


SETTINGS_FILE = Path(__file__).with_name("tab_settings.json")


def settings_key(name):
    """How a tab's name is matched in tab_settings.json: case, curly quotes
    and spacing don't matter ("I'm only sleeping" = "I’m Only Sleeping")."""
    return " ".join(name.replace("\u2019", "'").lower().split())


def apply_settings(ap, args):
    """Fill in options from this tab's entry in tab_settings.json (keyed by the
    text file's name without .txt). Options given on the command line win."""
    if not SETTINGS_FILE.exists():
        return
    import json
    entries = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    entry = next((v for k, v in entries.items()
                  if not k.startswith("_") and settings_key(k) == settings_key(args.input.stem)), None)
    if not entry:
        return
    used = []
    for key, value in entry.items():
        if key.startswith("_"):          # "_comment" and the like
            continue
        dest = key.replace("-", "_")
        if dest not in vars(args) or dest in ("input", "mei"):
            raise SystemExit(f"{SETTINGS_FILE.name}: unknown setting {key!r} for {args.input.stem!r}")
        if getattr(args, dest) != ap.get_default(dest):
            continue                     # given on the command line
        if isinstance(value, list):
            value = ",".join(map(str, value))
        if dest == "output":
            value = args.input.parent / value
        setattr(args, dest, value)
        used.append(key)
    if used:
        print(f"Settings from {SETTINGS_FILE.name}: {', '.join(used)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("input", type=Path, help="the text tab (.txt)")
    ap.add_argument("-o", "--output", type=Path, help="PDF to write (default: next to the input)")
    ap.add_argument("--title", help='song title (default: from "Artist - Title.txt")')
    ap.add_argument("--artist", help="artist or composer shown at the top right")
    ap.add_argument("--credit", default="arranged by Justin T Mulvey",
                    help="credit line under the artist (default: %(default)s; \"\" for none)")
    ap.add_argument("--tuning", default=STANDARD_TUNING, help='low to high, e.g. "D A D G B E"')
    ap.add_argument("--key", help="major key for the key signature, e.g. G or Bb (default: guessed from the chords)")
    ap.add_argument("--frets", choices=["auto", "join", "split"], default="auto",
                    help='how to read two-digit runs like "10" (default: auto)')
    ap.add_argument("--note", default=HEADER_NOTE[0],
                    help='note at the top left (default: "%(default)s"; "" for none)')
    ap.add_argument("--bpm", type=int,
                    help='tempo shown as "(quarter note) = N" at the top left (default: a "BPM = N" first line; 0 for none)')
    ap.add_argument("--line-breaks", default="",
                    help='start a new line after these bars, e.g. "2" or "2,6,10" '
                         '(the rest are laid out automatically), or "text": lines as in the text tab')
    # Road map, in bar numbers as the bars come in the text (1 = its first bar).
    ap.add_argument("--repeat", default="", help='repeat signs around bars, e.g. "1-15" or "1-4,9-12"')
    ap.add_argument("--segno", default="", help="bar(s) starting with a segno sign")
    ap.add_argument("--to-coda", default="", help='bar(s) ending with "To Coda"')
    ap.add_argument("--ds-al-coda", default="", help='bar(s) ending with "D.S. al Coda"')
    ap.add_argument("--fine", default="", help='bar(s) ending with "Fine" (where a D.S. al Fine ends)')
    ap.add_argument("--ds-al-fine", default="", help='bar(s) ending with "D.S. al Fine"')
    ap.add_argument("--coda", default="", help="bar(s) starting with a coda sign")
    ap.add_argument("--omit-bars", default="", help='bars of the text to leave out, e.g. "22-25"')
    ap.add_argument("--form", default="",
                    help='song order, sections separated by "|", e.g. "Verse | Chorus | Verse | Outro": '
                         'printed under the music unless the road map options show it')
    ap.add_argument("--mei", action="store_true", help="also save the intermediate .mei score")
    ap.add_argument("--no-play", dest="play", action="store_false",
                    help='skip the player file ("<name>.play.json", written next to the PDF)')
    args = ap.parse_args()
    apply_settings(ap, args)

    text = args.input.read_text(encoding="utf-8-sig", errors="replace")
    # "BPM = 110" as the first line: the tempo, printed as "♩ = 110" at the top left.
    first, _, rest = text.lstrip("\r\n").partition("\n")
    bpm = TEMPO_LINE.match(first)
    if bpm:
        text = rest
    # A song order at the bottom ("Intro | Verse | Verse", may run over several lines): the
    # --form, unless one is given.
    lines = text.rstrip().splitlines()
    last_staff = max((i for i, l in enumerate(lines) if STAFF_LINE.match(l)), default=len(lines))
    order = [l for l in lines[last_staff + 1:] if l.strip()]
    if order and any("|" in l for l in order) and not any(is_chord_line(l) for l in order):
        lines = lines[:last_staff + 1]
        text = "\n".join(lines)
        if not args.form:
            args.form = " | ".join(x.strip() for x in "|".join(order).split("|") if x.strip())
    TEMPO[0] = args.bpm if args.bpm is not None else (int(bpm.group(1) or bpm.group(2)) if bpm else None)
    TEMPO_TEXT[0] = bpm.group(3) if bpm else ""
    guessed_title, guessed_artist = title_from_filename(args.input.stem)
    title = args.title or guessed_title
    artist = args.artist if args.artist is not None else guessed_artist

    tuning_names = args.tuning.replace(",", " ").split()
    tuning_midi = []
    for name in tuning_names:
        pc = PITCH_CLASS[name.lower()]
        tuning_midi.append(pc)
    # Place each string just above the previous one, starting near low E.
    placed = []
    for i, pc in enumerate(tuning_midi):
        target = [40, 45, 50, 55, 59, 64][i] if len(tuning_midi) == 6 else 40 + 5 * i
        candidates = [pc + 12 * o for o in range(1, 8)]
        placed.append(min(candidates, key=lambda m: abs(m - target)))
    tuning_midi = placed

    measures = parse_text(text, len(tuning_midi))
    for n, m in enumerate(measures, start=1):
        m["src"] = n                     # bar number in the text, for the road map
    try:
        road = {key: bar_numbers(getattr(args, key)) for key in ("segno", "to_coda", "ds_al_coda", "coda", "fine", "ds_al_fine")}
        road["repeat_start"] = {r[0] for r in bar_ranges(args.repeat)}
        road["repeat_end"] = {r[1] for r in bar_ranges(args.repeat)}
        omit = bar_numbers(args.omit_bars)
    except ValueError:
        raise SystemExit('Bar options take bar numbers or ranges, e.g. "13" or "1-15,18-21"')
    measures = [m for m in measures if m["src"] not in omit]
    # Empty bars after the last note (blank staff left at the end) aren't printed.
    while measures and not any(ch.isdigit() for s in measures[-1]["strings"] for ch in s):
        measures.pop()
    if not measures:
        raise SystemExit("No tab staffs found (expected blocks of 6 lines like 'e|--0--|').")

    sig = KEY_BY_NAME[args.key] if args.key else guess_key(measures)
    try:
        line_breaks = ("text" if args.line_breaks.strip().lower() == "text"
                       else {int(n) for n in args.line_breaks.replace(",", " ").split()})
    except ValueError:
        raise SystemExit('--line-breaks takes bar numbers, e.g. "2,6", or "text"')
    mei = build_mei(measures, title, artist, args.credit, tuning_midi, sig, args.frets,
                    line_breaks, road)

    # Default name "Artist – Title.pdf" (as the tabs folder names them), next to the input.
    name = f"{artist} – {title}" if artist else title
    out = args.output or args.input.with_name(re.sub(r'[\\/:*?"<>|]+', "", name) + ".pdf")
    if args.mei:
        out.with_suffix(".mei").write_text(mei, encoding="utf-8")
    TITLE_FOR_METADATA[0] = title
    HEADER_NOTE[0] = args.note
    # The song order is printed only when no repeat signs or jumps already show it; the
    # player checks its playing order against it either way.
    SONG_ORDER[0] = "" if any(road.values()) else args.form
    boxes = {} if args.play else None
    pages = render_pdf(mei, str(out), boxes)
    if args.play:
        # The player's file, next to the PDF: generate_tabs.py copies it to the site.
        data = play_data(PLAY_BARS, road, boxes, TEMPO[0], re.search(r"swing", TEMPO_TEXT[0], re.I),
                         len(tuning_midi), args.form)
        missing = sum(b is None for b in data["bars"])
        if missing:
            print(f"Player: {missing} bar(s) not found on the pages; they won't be highlighted.")
        play_file = out.with_suffix(".play.json")
        play_file.write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8")
        print(f"Player file -> {play_file}")

    key_name = next(k for k, v in KEY_BY_NAME.items() if v == sig)
    print(f"{title}: {len(measures)} measures, key {key_name} major, {pages} page(s) -> {out}")


if __name__ == "__main__":
    main()
