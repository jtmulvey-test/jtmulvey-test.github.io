"""Convert guitar tab PDFs into page images for the website's tab viewer.

Source PDFs are only read, never modified. Output goes to a separate folder:

    <output_folder>/<folder>/<song-slug>/1.png, 2.png, ...

and the song list is written to data/tabs.json next to this script.

The output folder is named JM_Tabs and always mirrors the current PDFs:
song folders whose PDF was moved or deleted are removed from it. To publish,
replace pCloud: Public Folder / JM_Tabs with this folder, so the images are
served from tabs_base_url.

Folders listed in extra_folders (e.g. additional_tabs) are marked
"extra": true in tabs.json; the viewer hides them until "Show all tabs" is on.

Each song folder also gets "<Title-With-Dashes>.pdf" (e.g. Here-Comes-The-Sun.pdf), built from its page images (one
image per page, at the original page size), which the viewer's PDF button
opens for downloading or printing.

A PDF made by text_tab_to_pdf.py has "<name>.play.json" next to it, the player's
notes and bar positions. It is copied to data/play/<folder>/<song-slug>.json in
this repo (served with the site) and the tab's entry gets "play": that path.

Pages whose images already exist and are newer than their PDF are skipped,
so re-running after adding a few tabs is quick.

Run:  python data/generate_tabs.py
Needs: pip install pymupdf
"""
import json
import os
import re
import unicodedata
from pathlib import Path

import pymupdf


# ==========================
# Folders and URLs
# ==========================

source_folder = Path(
    r"C:\Users\Han Solo\OneDrive - UC Irvine\Documents"
    r"\SPYDER\websites\music_website\tabs"
)

output_folder = Path(
    r"C:\Users\Han Solo\OneDrive - UC Irvine\Documents"
    r"\SPYDER\websites\music_website\JM_Tabs"
)

tabs_base_url = (
    "https://filedn.com/"
    "lbA2Vsf4s7Fj5KoVfXs5UL4/"
    "JM_Tabs/"
)

json_path = Path(__file__).resolve().parent / "tabs.json"

# Player files (copied from "<name>.play.json" next to a PDF), served with the site.
play_folder = Path(__file__).resolve().parent / "play"

# Source folders shown only when the viewer's "Show all tabs" is on.
extra_folders = {"additional_tabs"}

# Source folders listed first in the viewer, in this order.
first_folders = ["original_arrangements"]


# ==========================
# Settings
# ==========================

render_dpi = 300

# Grayscale PNG keeps notation crisp and small. A page that compresses
# badly as PNG (e.g. a photo-like scan) is saved as JPEG instead.
png_max_bytes = 1200 * 1024
jpeg_quality = 85


# ==========================
# Helpers
# ==========================

def pretty(stem):
    """Turn a filename stem into a readable title (same rules as server.py)."""
    name = stem.replace("_", " ")

    if " " not in stem:
        name = name.replace("-", " ")

    if name.lower().startswith("tab "):
        name = name[4:]

    name = " ".join(name.split())

    if name.islower() or name.isupper():
        name = name.title()

    return name


def slugify(text):
    """URL-safe folder name: lowercase letters, digits and hyphens."""
    text = (
        unicodedata.normalize("NFKD", text)
        .encode("ascii", "ignore")
        .decode("ascii")
        .lower()
        .replace("&", " and ")
        .replace("'", "")
    )

    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")

    return text or "tab"


def file_title(title):
    """The title as a file name: every word capitalized, words joined by dashes,
    characters Windows can't use dropped (e.g. Here-Comes-The-Sun)."""
    name = re.sub(r'[\\/:*?"<>|]+', "", title)
    words = re.split(r"[\s\-\u2013\u2014]+", name)
    return "-".join(w[:1].upper() + w[1:] for w in words if w).strip(".") or "Tab"


def is_up_to_date(page_file, pdf_mtime):
    return (
        page_file.exists()
        and page_file.stat().st_mtime >= pdf_mtime
    )


def render_page(page, song_folder, number, pdf_mtime):
    """Render one page; return its file name and aspect ratio (width / height)."""
    rect = page.rect
    ratio = round(rect.width / rect.height, 6)

    for ext in (".png", ".jpg"):
        existing = song_folder / f"{number}{ext}"

        if is_up_to_date(existing, pdf_mtime):
            return existing.name, ratio, False

    pix = page.get_pixmap(dpi=render_dpi, colorspace=pymupdf.csGRAY)

    png_file = song_folder / f"{number}.png"
    jpg_file = song_folder / f"{number}.jpg"

    png_bytes = pix.tobytes("png")

    if len(png_bytes) <= png_max_bytes:
        png_file.write_bytes(png_bytes)
        jpg_file.unlink(missing_ok=True)
        return png_file.name, ratio, True

    pix.save(str(jpg_file), jpg_quality=jpeg_quality)
    png_file.unlink(missing_ok=True)
    return jpg_file.name, ratio, True


# ==========================
# Main
# ==========================

def main():
    def sort_key(p):
        rel = p.relative_to(source_folder)
        folder = rel.parts[0] if len(rel.parts) > 1 else ""
        first = first_folders.index(folder) if folder in first_folders else len(first_folders)
        return (folder in extra_folders, first, rel.as_posix().lower())

    # first_folders first, then the other main folders, extra folders last.
    pdfs = sorted(
        (
            p for p in source_folder.rglob("*")
            if p.is_file()
            and p.suffix.lower() == ".pdf"
            and not p.name.startswith("~$")
        ),
        key=sort_key,
    )

    tabs = []
    used_slugs = set()
    rendered = skipped = 0

    for pdf in pdfs:
        rel = pdf.relative_to(source_folder)
        folder = rel.parts[0] if len(rel.parts) > 1 else ""

        slug = slugify(pdf.stem)
        unique = slug
        n = 2

        while (folder, unique) in used_slugs:
            unique = f"{slug}-{n}"
            n += 1

        used_slugs.add((folder, unique))

        song_folder = output_folder / (folder or "unsorted") / unique
        song_folder.mkdir(parents=True, exist_ok=True)

        pdf_mtime = pdf.stat().st_mtime
        pages = []

        # Opened from bytes so the source file is only ever read.
        sizes = []
        with pymupdf.open(stream=pdf.read_bytes(), filetype="pdf") as doc:
            for i, page in enumerate(doc, start=1):
                name, ratio, did_render = render_page(
                    page, song_folder, i, pdf_mtime
                )

                pages.append({"file": name, "ratio": ratio})
                sizes.append((page.rect.width, page.rect.height))

                if did_render:
                    rendered += 1
                else:
                    skipped += 1

        # A PDF of the page images for the viewer's download / print button.
        pdf_copy = song_folder / f"{file_title(pretty(pdf.stem))}.pdf"
        # Remove an older PDF under another name first. Windows ignores case, so
        # girl.pdf would otherwise pass for Girl.pdf and then be pruned below.
        for f in song_folder.glob("*.pdf"):
            if f.name != pdf_copy.name:
                f.unlink()
        if not is_up_to_date(pdf_copy, pdf_mtime):
            with pymupdf.open() as out:
                for p, (w, h) in zip(pages, sizes):
                    new = out.new_page(width=w, height=h)
                    new.insert_image(new.rect, filename=str(song_folder / p["file"]))
                out.set_metadata({"title": pretty(pdf.stem)})
                out.save(str(pdf_copy), garbage=3, deflate=True)

        entry = {
            "title": pretty(pdf.stem),
            "folder": folder,
            "path": f"{folder or 'unsorted'}/{unique}",
            "pdf": pdf_copy.name,
            "pages": pages,
        }

        if folder in extra_folders:
            entry["extra"] = True

        play_src = pdf.with_suffix(".play.json")
        if play_src.exists():
            play_file = play_folder / (folder or "unsorted") / f"{unique}.json"
            play_file.parent.mkdir(parents=True, exist_ok=True)
            data = play_src.read_bytes()
            if not play_file.exists() or play_file.read_bytes() != data:
                play_file.write_bytes(data)
            entry["play"] = play_file.relative_to(json_path.parent.parent).as_posix()

        tabs.append(entry)

        # Drop page images left over from a version with more pages.
        keep = {p["file"] for p in pages} | {pdf_copy.name}
        for f in song_folder.iterdir():
            if f.is_file() and f.name not in keep:
                f.unlink()

        print(f"{len(pages):>3} page(s)  {rel.as_posix()}")

    # Remove song folders (and emptied folders) whose PDF is gone, so the
    # output folder can replace JM_Tabs on pCloud as-is.
    current = {output_folder / t["path"] for t in tabs}
    removed = 0
    for top in output_folder.iterdir():
        if not top.is_dir():
            continue
        for song in top.iterdir():
            if song.is_dir() and song not in current:
                for f in song.iterdir():
                    f.unlink()
                song.rmdir()
                removed += 1
        if not any(top.iterdir()):
            top.rmdir()

    # Player files whose tab is gone or no longer has one.
    keep_play = {json_path.parent.parent / t["play"] for t in tabs if "play" in t}
    if play_folder.exists():
        for f in play_folder.rglob("*.json"):
            if f not in keep_play:
                f.unlink()
        for d in sorted(play_folder.rglob("*"), reverse=True):
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()

    data = {"base": tabs_base_url, "tabs": tabs}

    json_path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    print()
    print(f"{len(tabs)} tabs, {rendered} pages rendered, {skipped} already up to date, {removed} old song folders removed")
    print(f"Images: {output_folder}")
    print(f"Song list: {json_path}")


if __name__ == "__main__":
    main()
