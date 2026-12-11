"""Convert guitar tab PDFs into page images for the website's tab viewer.

Source PDFs are only read, never modified. Output goes to a separate folder:

    <output_folder>/<folder>/<song-slug>/1.png, 2.png, ...

and the song list is written to data/tabs.json next to this script.

After running, upload the CONTENTS of the output folder ("tabs_images":
beatles/, rock_and_pop/, ...) into pCloud: Public Folder / JM_Tabs, so the
images are served from tabs_base_url.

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
    r"\SPYDER\websites\music_website\tabs_images"
)

tabs_base_url = (
    "https://filedn.com/"
    "lbA2Vsf4s7Fj5KoVfXs5UL4/"
    "JM_Tabs/"
)

json_path = Path(__file__).resolve().parent / "tabs.json"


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
    pdfs = sorted(
        p for p in source_folder.rglob("*")
        if p.is_file()
        and p.suffix.lower() == ".pdf"
        and not p.name.startswith("~$")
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
        with pymupdf.open(stream=pdf.read_bytes(), filetype="pdf") as doc:
            for i, page in enumerate(doc, start=1):
                name, ratio, did_render = render_page(
                    page, song_folder, i, pdf_mtime
                )

                pages.append({"file": name, "ratio": ratio})

                if did_render:
                    rendered += 1
                else:
                    skipped += 1

        tabs.append({
            "title": pretty(pdf.stem),
            "folder": folder,
            "path": f"{folder or 'unsorted'}/{unique}",
            "pages": pages,
        })

        print(f"{len(pages):>3} page(s)  {rel.as_posix()}")

    data = {"base": tabs_base_url, "tabs": tabs}

    json_path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    print()
    print(f"{len(tabs)} tabs, {rendered} pages rendered, {skipped} already up to date")
    print(f"Images: {output_folder}")
    print(f"Song list: {json_path}")


if __name__ == "__main__":
    main()
