#!/usr/bin/env python3
"""Build the website of the book (index.html and its files) from the book sources.

The book folder is only read. Everything is written into the folder of this script.

Inputs read from the book folder:
    preamble.tex              title, subtitle and author (\\title, \\author)
    frontmatter/preface.tex   abstract, version and date (title page)
    book.aux                  parts, chapters and start pages (fallback audit/numbering.aux)
    book.pdf, book_A4_2up.pdf full book and print version
    print_edition/*.pdf       two-volume print edition, covers, bookbinder notes (EN, PL)
    NOTEBOOKS.md              chapter -> notebooks mapping
    notebooks/*.ipynb         companion notebooks
    requirements.txt          Python dependencies of the notebooks
    references/*.bib          bibliography
    ../cover_proposals/final/cover_front.{pdf,png}   designed front cover (optional)

Outputs:
    index.html, cover.webp, references.bib, requirements.txt, CITATION.cff,
    notebooks/ChapNN/*.ipynb, notebooks/figures/.gitkeep,
    preview_downloads/  (not in git; these files are the assets of a GitHub release)
        PREFIX.pdf, PREFIX_A4_2up.pdf         full book and print version
        PREFIX_prologue.pdf                   unnumbered chapter whose title starts with "Prologue"
        PREFIX_chapter_NN.pdf                 one PDF per numbered chapter
        PREFIX_cover.pdf, PREFIX_cover.png    designed front cover
        PREFIX_notebooks.zip                  all notebooks
        PREFIX_chapter_NN_notebooks.zip       notebooks of one chapter (shared ones in each)
        Volume_I.pdf, Volume_II.pdf, Volume_I_cover.pdf, Volume_II_cover.pdf,
        bookbinder_note_EN.pdf, bookbinder_note_PL.pdf
                                              print edition, under the names the notes refer to
    README.md, LICENSE, .gitignore, .nojekyll  (only written when missing)

The page lists the prologue and the chapters by part (Contents) and all notebooks by chapter
(Notebooks). A book without a prologue, or a book.pdf older than the sources, is handled: the
prologue entry and its PDF are then left out.

Usage:
    python make_site.py --preview          links point to preview_downloads/ (open index.html from disk)
    python make_site.py --release v1.0     links point to the GitHub release v1.0
    python make_site.py                    release mode, tag v<version on the title page>

Requirements: Python 3.9+, Pillow, poppler-utils (pdftotext, pdftoppm, pdfinfo), Ghostscript (gs).
Re-running is idempotent: files are rewritten only when their content changes, and chapter
PDFs are cut again only when book.pdf or the page ranges change.
"""

import argparse
import datetime
import hashlib
import html
import io
import json
import re
import shutil
import subprocess
import sys
import unicodedata
import zipfile
from pathlib import Path

SITE = Path(__file__).resolve().parent
DEFAULT_BOOK = SITE.parent / "book_version_1"

ORG = "quantummechanicsbook"
REPO = f"{ORG}/{ORG}.github.io"
SITE_URL = f"https://{ORG}.github.io/"
REPO_URL = f"https://github.com/{REPO}"
COLAB_BASE = f"https://colab.research.google.com/github/{REPO}/blob/main/"
GITHUB_BLOB = f"{REPO_URL}/blob/main/"
RELEASE_BASE = f"{REPO_URL}/releases/download/"

DOWNLOADS = SITE / "preview_downloads"
PREFIX = ORG  # file name prefix of the release assets
FULL_PDF = f"{PREFIX}.pdf"
PRINT_PDF = f"{PREFIX}_A4_2up.pdf"
NB_ZIP = f"{PREFIX}_notebooks.zip"
PROLOGUE_PDF = f"{PREFIX}_prologue.pdf"
COVER_PDF = f"{PREFIX}_cover.pdf"
COVER_PNG = f"{PREFIX}_cover.png"
COVER_DIR = SITE.parent / "cover_proposals" / "final"
ROUTE_MAP_SRC = SITE.parent / "cover_proposals" / "png" / "cover_4_route_map.png"
MANIFEST = DOWNLOADS / ".build_manifest.json"
# Print edition, read from book/print_edition/. The assets keep their file names, because the
# bookbinder notes refer to the files by these names.
PRINT_EDITION = [
    ("Volume_I.pdf", "Volume I", True),
    ("Volume_II.pdf", "Volume II", True),
    ("Volume_I_cover.pdf", "Cover of Volume I", False),
    ("Volume_II_cover.pdf", "Cover of Volume II", False),
    ("bookbinder_note_EN.pdf", "Bookbinder note in English", False),
    ("bookbinder_note_PL.pdf", "Bookbinder note in Polish", False),
]


# --------------------------------------------------------------------------- helpers

def log(msg):
    print(msg, flush=True)


def write_if_changed(path, data):
    """Write text or bytes only when the content differs. Returns True if written."""
    path = Path(path)
    if isinstance(data, str):
        data = data.encode("utf-8")
    if path.exists() and path.read_bytes() == data:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return True


def copy_if_changed(src, dst):
    src, dst = Path(src), Path(dst)
    if dst.exists() and dst.stat().st_size == src.stat().st_size and dst.read_bytes() == src.read_bytes():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return True


def file_id(path):
    st = Path(path).stat()
    return {"size": st.st_size, "mtime": int(st.st_mtime)}


def human_size(n):
    if n >= 1024 * 1024:
        return f"{n / 1024 / 1024:.1f}\u00a0MB"  # no-break space, so the unit stays with the number
    return f"{max(1, round(n / 1024))}\u00a0kB"


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw).stdout


def braced(s, i):
    """Return (content, index after closing brace) for the group that opens at s[i] == '{'."""
    assert s[i] == "{", s[i:i + 20]
    depth = 0
    for j in range(i, len(s)):
        c = s[j]
        if c == "\\":
            continue
        if c == "{" and (j == 0 or s[j - 1] != "\\"):
            depth += 1
        elif c == "}" and s[j - 1] != "\\":
            depth -= 1
            if depth == 0:
                return s[i + 1:j], j + 1
    raise ValueError("unbalanced braces")


def command_arg(s, name):
    """Content of the first argument of \\name{...} in s, or None."""
    m = re.search(r"\\" + name + r"\s*\{", s)
    if not m:
        return None
    return braced(s, m.end() - 1)[0]


# --------------------------------------------------------------------------- LaTeX to text

ACCENTS = {"'": "\u0301", "`": "\u0300", '"': "\u0308", "^": "\u0302", "~": "\u0303",
           "=": "\u0304", ".": "\u0307", "v": "\u030c", "H": "\u030b", "c": "\u0327",
           "k": "\u0328", "u": "\u0306", "r": "\u030a"}
LETTERS = {"l": "ł", "L": "Ł", "o": "ø", "O": "Ø", "ss": "ß", "ae": "æ", "AE": "Æ", "aa": "å", "AA": "Å"}
KEEP_ARG = ["emph", "textit", "textbf", "textsc", "textrm", "textsf", "texttt", "text", "mbox", "url", "mathrm"]
DROP_ARG = ["cite", "citep", "citet", "ref", "eqref", "label", "footnote", "index", "vspace", "hspace",
            "color", "addcontentsline", "markboth"]


def replace_command(s, name, fn, nargs=1):
    """Replace \\name{a}{b}... by fn(a, b, ...), handling nested braces."""
    out, i = [], 0
    pat = re.compile(r"\\" + name + r"(?![A-Za-z])\s*(\[[^\]]*\])?\s*(?=\{)")
    while True:
        m = pat.search(s, i)
        if not m:
            out.append(s[i:])
            return "".join(out)
        out.append(s[i:m.start()])
        j, args = m.end(), []
        for _ in range(nargs):
            while j < len(s) and s[j] in " \n":
                j += 1
            a, j = braced(s, j)
            args.append(a)
        out.append(fn(*args))
        i = j


def latex_to_text(s):
    s = re.sub(r"(?<!\\)%.*", "", s)
    s = replace_command(s, "texorpdfstring", lambda a, b: b, 2)
    s = replace_command(s, "href", lambda a, b: b, 2)
    for c in DROP_ARG:
        s = re.sub(r"~?(?=\\" + c + r"\b)", "", s)
        s = replace_command(s, c, lambda a: "")
    for c in KEEP_ARG:
        s = replace_command(s, c, lambda a: a)
    for k, v in sorted(LETTERS.items(), key=lambda kv: -len(kv[0])):
        s = re.sub(r"\{\\" + k + r"\}|\\" + k + r"(?![A-Za-z])(\{\})?\s?", v, s)

    def acc(m):
        return unicodedata.normalize("NFC", m.group(2) + ACCENTS[m.group(1)])
    s = re.sub(r"\{\\([vHckur])\s*\{?([A-Za-z])\}?\}", acc, s)
    s = re.sub(r"\\([vHckur])(?:\{([A-Za-z])\}|\s+([A-Za-z]))",
               lambda m: unicodedata.normalize("NFC", (m.group(2) or m.group(3)) + ACCENTS[m.group(1)]), s)
    s = re.sub(r"\{\\(['`\"^~=.])\s*\{?([A-Za-z])\}?\}", acc, s)
    s = re.sub(r"\\(['`\"^~=.])\s*\{?([A-Za-z])\}?", acc, s)
    s = s.replace("``", "\u201c").replace("''", "\u201d").replace("'", "\u2019")
    s = s.replace("---", "\u2014").replace("--", "\u2013")
    s = s.replace("\\,", "\u2009").replace("\\ ", " ").replace("~", "\u00a0")
    s = re.sub(r"\\([%&#_$])", r"\1", s)
    s = s.replace("\\\\", " ")
    s = re.sub(r"\$([^$]*)\$", lambda m: re.sub(r"\\([A-Za-z]+)", r"\1", m.group(1)), s)
    s = re.sub(r"\\[A-Za-z]+\*?(\[[^\]]*\])?", "", s)
    s = s.replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", s).strip()


# --------------------------------------------------------------------------- readers

def read_title_author(book):
    pre = (book / "preamble.tex").read_text(encoding="utf-8")
    title_raw = command_arg(pre, "title")
    parts = re.split(r"\\\\(?:\[[^\]]*\])?", title_raw)
    title = latex_to_text(parts[0])
    subtitle = [latex_to_text(x) for x in parts[1:] if latex_to_text(x)]  # one entry per subtitle line
    author_raw = command_arg(pre, "author")
    lines = []
    for ln in re.split(r"\\\\(?:\[[^\]]*\])?", author_raw):
        if "mailto" in ln or "@" in ln:
            continue  # the e-mail address is never put on the site
        t = latex_to_text(ln)
        if t:
            lines.append(t)
    return title, subtitle, lines


def read_title_page(book):
    """Abstract paragraphs, version and date from the title page in preface.tex."""
    tex = (book / "frontmatter" / "preface.tex").read_text(encoding="utf-8")
    m = re.search(r"\\begin\{titlepage\}(.*?)\\end\{titlepage\}", tex, re.S)
    if not m:
        sys.exit("ERROR: no titlepage environment in frontmatter/preface.tex")
    tp = m.group(1)
    a = re.search(r"Abstract\}\s*(?:\\par)?(.*?)(?:\\noindent\s*\{\\color|\\vfill|\\noindent\s*Book version|\\noindent\s*Version|$)", tp, re.S)
    if not a:
        sys.exit("ERROR: no abstract found on the title page")
    body = re.sub(r"\\(medskip|smallskip|bigskip|noindent|par)\b", "\n\n", a.group(1))
    paras = [latex_to_text(p) for p in re.split(r"\n\s*\n", body)]
    paras = [p for p in paras if p]
    if not paras:
        sys.exit("ERROR: the abstract on the title page is empty")
    # the edition is set once, in preamble.tex: \newcommand{\bookversion}{X.Y} and \bookdate
    pre = (book / "preamble.tex").read_text(encoding="utf-8")
    mv = re.search(r"\\newcommand\{\\bookversion\}\{([^}]*)\}", pre)
    md = re.search(r"\\newcommand\{\\bookdate\}\{([^}]*)\}", pre)
    if mv:
        return paras, mv.group(1).strip(), (md.group(1).strip() if md else "")
    v = re.search(r"Book version\s+([^\s\\]+)\s*(?:\\hfill)?\s*([^\n\\]*)", tp)
    version = v.group(1) if v else "1"
    date = latex_to_text(v.group(2)) if v else ""
    return paras, version, date


def read_toc(book):
    aux = book / "book.aux"
    if not aux.exists():
        aux = book / "audit" / "numbering.aux"
    txt = aux.read_text(encoding="utf-8", errors="replace")
    entries = []
    for m in re.finditer(r"\\contentsline\s*\{(part|chapter)\}", txt):
        j = m.end()
        while txt[j] == " ":
            j += 1
        title, j = braced(txt, j)
        page, j = braced(txt, j)
        kind = m.group(1)
        num = None
        nm = re.match(r"\s*\\numberline\s*\{([^}]*)\}(.*)", title, re.S)
        if nm:
            num, title = nm.group(1), nm.group(2)
        title = latex_to_text(title)
        if kind == "part":
            pm = re.match(r"Part\s+(\S+)\s+(.*)", title)
            num, title = (pm.group(1), pm.group(2)) if pm else (None, title)
        entries.append({"kind": kind, "num": num, "title": title, "page": page})
    return aux, entries


def read_notebook_map(book):
    """List of (chapter number, [(nb number, title, file name), ...]) from NOTEBOOKS.md."""
    md = (book / "NOTEBOOKS.md").read_text(encoding="utf-8")
    chapters, cur = {}, None
    for ln in md.splitlines():
        h = re.match(r"##\s+Chapter\s+(\d+)", ln)
        if h:
            cur = int(h.group(1))
            chapters[cur] = []
            continue
        it = re.match(r"\s*[-*]\s+\[(\S+)\s+·\s+(.*?)\]\((?:notebooks/)?([^)]+\.ipynb)\)", ln)
        if it and cur is not None:
            chapters[cur].append((it.group(1), latex_to_text(it.group(2)), Path(it.group(3)).name))
    return chapters


# --------------------------------------------------------------------------- PDF work

def pdf_pages(pdf):
    return int(re.search(r"Pages:\s+(\d+)", run(["pdfinfo", str(pdf)])).group(1))


def page_lines(pdf, p):
    out = subprocess.run(["pdftotext", "-q", "-f", str(p), "-l", str(p), "-layout", str(pdf), "-"],
                         capture_output=True, text=True).stdout
    return [ln.strip() for ln in out.splitlines() if ln.strip()]


def boundary_ok(pdf, entry, pdfpage):
    lines = page_lines(pdf, pdfpage)
    if not lines:
        return False
    norm = lambda t: re.sub(r"\W+", "", t).lower()
    if entry["kind"] == "part":
        return re.fullmatch(r"Part\s+" + re.escape(entry["num"]), lines[0]) is not None
    if entry["num"]:
        return re.fullmatch(r"Chapter\s+" + re.escape(entry["num"]), lines[0]) is not None
    return norm(lines[0]).startswith(norm(entry["title"])[:20])


def is_prologue(e):
    """The unnumbered chapter in the main matter whose title starts with 'Prologue'."""
    return e["kind"] == "chapter" and not e["num"] and e["page"].isdigit() and e["title"].startswith("Prologue")


def find_offset(pdf, entries):
    """PDF page = printed page + offset, found from the first numbered chapter and checked on all boundaries."""
    arabic = [e for e in entries if e["page"].isdigit()]
    first = next(e for e in arabic if e["kind"] == "chapter" and e["num"])
    for off in range(0, 60):
        if boundary_ok(pdf, first, int(first["page"]) + off):
            bad = [e for e in arabic if not boundary_ok(pdf, e, int(e["page"]) + off)]
            # unnumbered back matter (e.g. the bibliography) may start mid-page under another heading
            for e in [x for x in bad if x["kind"] == "chapter" and not x["num"] and not is_prologue(x)]:
                log(f"  note: '{e['title']}' does not open page {e['page']}; it starts within the page")
            # the prologue is cut into its own PDF, so its first page must be right
            bad = [e for e in bad if e["kind"] == "part" or e["num"] or is_prologue(e)]
            if bad:
                sys.exit("ERROR: offset %d fits chapter %s but not %s. Is the aux file older than book.pdf?"
                         % (off, first["num"], ", ".join(f"{b['kind']} {b['num'] or b['title']}" for b in bad)))
            return off
    sys.exit("ERROR: could not locate the first chapter heading in book.pdf")


def cut_pdf(src, a, b, dst):
    """Pages a..b (PDF numbering, inclusive) of src into dst. Ghostscript keeps fonts shared,
    whereas pdfseparate + pdfunite copy every resource into every page (37 MB for one chapter)."""
    tmp = dst.with_suffix(".tmp.pdf")
    run(["gs", "-q", "-dBATCH", "-dNOPAUSE", "-dSAFER", "-sDEVICE=pdfwrite",
         f"-dFirstPage={a}", f"-dLastPage={b}", f"-sOutputFile={tmp}", str(src)])
    if pdf_pages(tmp) != b - a + 1:
        sys.exit(f"ERROR: {dst.name} has the wrong number of pages")
    tmp.replace(dst)


def make_cover(pdf, out):
    from PIL import Image
    tmpdir = DOWNLOADS / ".cover_tmp"
    tmpdir.mkdir(parents=True, exist_ok=True)
    run(["pdftoppm", "-f", "1", "-l", "1", "-png", "-scale-to-x", "560", "-scale-to-y", "-1",
         str(pdf), str(tmpdir / "p")])
    png = sorted(tmpdir.glob("p*.png"))[0]
    im = Image.open(png).convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "WEBP", quality=78, method=6)
    shutil.rmtree(tmpdir)
    write_if_changed(out, buf.getvalue())
    return im.size


def save_webp(im, out, max_bytes, q=86):
    """Save im as WebP, lowering the quality until the file is at most max_bytes."""
    while True:
        buf = io.BytesIO()
        im.save(buf, "WEBP", quality=q, method=6)
        if buf.tell() <= max_bytes or q <= 40:
            break
        q -= 6
    write_if_changed(out, buf.getvalue())
    return q


def find_map_region(pdf, last_page):
    """Page and box (pt) of the self-study map figure: the first page up to last_page with the
    heading '... self-study map' and, at or after it, a line starting with 'Part'. The figure is the
    block of non-white rows around that line; the boxes and arrows of the map make it contiguous."""
    for p in range(1, last_page + 1):
        lines = page_lines(pdf, p)
        if not any(ln.lower().endswith("self-study map") for ln in lines):
            continue
        for q in (p, p + 1):
            xml = run(["pdftotext", "-q", "-bbox-layout", "-f", str(q), "-l", str(q), str(pdf), "-"])
            words = [(float(y), w) for y, w in re.findall(r'<word xMin="[^"]*" yMin="([^"]*)"[^>]*>([^<]*)</word>', xml)]
            if q == p:  # only below the heading
                head = next((i for i, (_, w) in enumerate(words) if w.lower() == "self-study"), None)
                words = words[head:] if head is not None else []
            for (y, w), nxt in zip(words, words[1:] + [(0, "")]):
                if w in ("Part", "Parts") and re.fullmatch(r"[0IVX]+|and|to", nxt[1]):
                    return q, y
    return None, None


def make_map(pdf, last_page, out):
    """Crop the self-study map of the preface from book.pdf into out (WebP). Returns size or None."""
    from PIL import Image
    page, y = find_map_region(pdf, last_page)
    if page is None:
        return None
    dpi = 220
    tmpdir = DOWNLOADS / ".map_tmp"
    tmpdir.mkdir(parents=True, exist_ok=True)
    run(["pdftoppm", "-f", str(page), "-l", str(page), "-r", str(dpi), "-png", str(pdf), str(tmpdir / "p")])
    im = Image.open(sorted(tmpdir.glob("p*.png"))[0]).convert("RGB")
    shutil.rmtree(tmpdir)
    g = im.convert("L").point(lambda v: 255 if v > 246 else 0)
    w, h = g.size
    rows = [g.crop((0, r, w, r + 1)).getextrema()[0] == 0 for r in range(h)]  # True = row has ink
    r0 = int(y * dpi / 72)
    if not rows[r0]:
        return None
    top = r0
    while top > 0 and rows[top - 1]:
        top -= 1
    bot, gap = r0, 0
    while bot < h - 1 and gap < int(8 * dpi / 72):  # a white gap of 8 pt ends the figure
        bot += 1
        gap = 0 if rows[bot] else gap + 1
    bot -= gap
    box = g.crop((0, top, w, bot + 1)).point(lambda v: 255 - v).getbbox()
    pad = int(6 * dpi / 72)
    crop = im.crop((max(0, box[0] - pad), max(0, top - pad), min(w, box[2] + pad), min(h, bot + pad)))
    crop = crop.resize((1100, round(crop.height * 1100 / crop.width)), Image.LANCZOS)
    save_webp(crop, out, 150_000)
    return crop.size


def make_route_map(src, out):
    """The route-map cover concept, cropped to the map below the title. Returns size."""
    from PIL import Image
    im = Image.open(src).convert("RGB")
    w, h = im.size
    crop = im.crop((int(0.10 * w), int(0.325 * h), int(0.875 * w), int(0.945 * h)))
    crop = crop.resize((700, round(crop.height * 700 / crop.width)), Image.LANCZOS)
    save_webp(crop, out, 90_000)
    return crop.size


# --------------------------------------------------------------------------- build steps

def build_structure(entries, offset, npages):
    """Parts with chapters, each chapter with printed and PDF page ranges, and the prologue
    (an unnumbered chapter before Part I whose title starts with 'Prologue', or None)."""
    parts, front, back, prologue = [], [], [], None

    def ranges(k, e):
        nxt = next((x for x in entries[k + 1:] if x["page"].isdigit()), None)
        end = int(nxt["page"]) - 1 if nxt else npages - offset
        return {"title": e["title"], "page": int(e["page"]), "end": end,
                "pdf_first": int(e["page"]) + offset, "pdf_last": end + offset}

    arabic_started = False
    for k, e in enumerate(entries):
        if e["page"].isdigit():
            arabic_started = True
        if e["kind"] == "part":
            parts.append({"num": e["num"], "title": e["title"], "chapters": []})
        elif e["num"]:
            parts[-1]["chapters"].append(dict(ranges(k, e), num=int(e["num"])))
        elif is_prologue(e) and not parts and prologue is None:
            prologue = ranges(k, e)
        else:
            (back if arabic_started else front).append(e["title"])
    return parts, front, back, prologue


def build_downloads(book, parts, prologue, manifest):
    """Full and print PDF, the prologue PDF and one PDF per chapter. Stale cut PDFs are removed."""
    DOWNLOADS.mkdir(exist_ok=True)
    full, prn = book / "book.pdf", book / "book_A4_2up.pdf"
    copy_if_changed(full, DOWNLOADS / FULL_PDF)
    copy_if_changed(prn, DOWNLOADS / PRINT_PDF)
    old = manifest.get("chapters", {}) if manifest.get("book_pdf") == file_id(full) else {}
    cuts = [(PROLOGUE_PDF, prologue)] if prologue else []
    cuts += [(f"{PREFIX}_chapter_{ch['num']:02d}.pdf", ch) for part in parts for ch in part["chapters"]]
    new = {}
    for name, ch in cuts:
        rng = [ch["pdf_first"], ch["pdf_last"]]
        dst = DOWNLOADS / name
        if old.get(name) != rng or not dst.exists():
            log(f"  cutting {name} (PDF pages {rng[0]}-{rng[1]})")
            cut_pdf(full, rng[0], rng[1], dst)
        new[name] = rng
        ch["file"] = name
        ch["size"] = dst.stat().st_size
    for f in [*DOWNLOADS.glob(f"{PREFIX}_chapter_*.pdf"), DOWNLOADS / PROLOGUE_PDF]:
        if f.exists() and f.name not in new:
            log(f"  removing stale {f.name}")
            f.unlink()
    manifest["book_pdf"] = file_id(full)
    manifest["chapters"] = new


def build_print_edition(book):
    """Copy the print edition to the downloads. Returns {name: (size, pages)}."""
    missing = [n for n, _, _ in PRINT_EDITION if not (book / "print_edition" / n).is_file()]
    if missing:
        sys.exit("ERROR: missing in the book's print_edition/: " + ", ".join(missing)
                 + ". Build them with scripts/build_print_volumes.sh.")
    out = {}
    for name, _, _ in PRINT_EDITION:
        dst = DOWNLOADS / name
        copy_if_changed(book / "print_edition" / name, dst)
        out[name] = (dst.stat().st_size, pdf_pages(dst))
    return out


def build_cover_downloads():
    """Copy the designed front cover (PDF and PNG) to the downloads. Returns {name: size}."""
    out = {}
    for src, name in ((COVER_DIR / "cover_front.pdf", COVER_PDF), (COVER_DIR / "cover_front.png", COVER_PNG)):
        dst = DOWNLOADS / name
        if src.exists():
            copy_if_changed(src, dst)
            out[name] = dst.stat().st_size
        elif dst.exists():
            dst.unlink()
    return out


def copy_notebooks(book, nbmap):
    """notebooks/ChapNN/<original name>, each notebook stored once, in the first chapter that lists it."""
    home, missing = {}, []
    for chap in sorted(nbmap):
        for num, title, fname in nbmap[chap]:
            if fname in home:
                continue
            src = book / "notebooks" / fname
            if not src.exists():
                missing.append(fname)
                continue
            home[fname] = f"Chap{chap:02d}"
            copy_if_changed(src, SITE / "notebooks" / home[fname] / fname)
    for d in (SITE / "notebooks").glob("Chap*"):
        for f in d.glob("*.ipynb"):
            if home.get(f.name) != d.name:
                f.unlink()
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    # the notebooks save their figures to ../figures, i.e. notebooks/figures
    write_if_changed(SITE / "notebooks" / "figures" / ".gitkeep", "")
    # notebooks/*.ipynb only: retired files in notebooks/archive/ are neither listed nor published
    unlisted = sorted(p.name for p in (book / "notebooks").glob("*.ipynb") if p.name not in home)
    return home, missing, unlisted


ZIP_INSTALL = ("Install the dependencies and start JupyterLab from this folder:\n\n"
               "    python -m pip install -r requirements.txt\n"
               "    jupyter lab\n\n")


def write_zip(name, readme, members):
    """ZIP with one top folder: README.txt, requirements.txt, an empty notebooks/figures/ and
    members = [(path inside notebooks/, source file)]. Fixed time stamps keep it reproducible.
    Returns the size of the ZIP."""
    root = name[:-4] + "/"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        def add(arc, data):
            zi = zipfile.ZipInfo(root + arc, date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            z.writestr(zi, data)
        add("README.txt", readme)
        add("requirements.txt", (SITE / "requirements.txt").read_bytes())
        # the notebooks save their figures to ../figures, i.e. notebooks/figures
        zi = zipfile.ZipInfo(root + "notebooks/figures/", date_time=(2026, 1, 1, 0, 0, 0))
        zi.external_attr = (0o40755 << 16) | 0x10
        z.writestr(zi, b"")
        for arc, src in members:
            add("notebooks/" + arc, Path(src).read_bytes())
    write_if_changed(DOWNLOADS / name, buf.getvalue())
    return (DOWNLOADS / name).stat().st_size


def build_zip(home):
    readme = ("Companion notebooks of the book\n\n"
              f"Website: {SITE_URL}\n\n" + ZIP_INSTALL +
              "The notebooks are grouped by chapter in notebooks/ChapNN. The file 06_1_<title>.ipynb\n"
              "is Notebook 6.1 of the book and 06_S_exercises.ipynb is Notebook 6.S, the solutions of\n"
              "the exercises of Chapter 6. Figures are saved to notebooks/figures.\n")
    members = [(f"{chap}/{fname}", SITE / "notebooks" / chap / fname)
               for fname, chap in sorted(home.items(), key=lambda kv: (kv[1], kv[0]))]
    return write_zip(NB_ZIP, readme, members)


def build_chapter_zips(parts, nbmap, home):
    """One ZIP per chapter with all notebooks the chapter uses, shared ones included, in
    notebooks/ChapNN. Sets ch['nb_zip'] and ch['nb_zip_size']; removes ZIPs of chapters that
    no longer have notebooks."""
    made = set()
    for part in parts:
        for ch in part["chapters"]:
            n = ch["num"]
            nbs = [x for x in nbmap.get(n, []) if x[2] in home]
            if not nbs:
                continue
            name = f"{PREFIX}_chapter_{n:02d}_notebooks.zip"
            readme = (f"Notebooks of Chapter {n}, {ch['title']}\n\n"
                      f"Website: {SITE_URL}\n\n" + ZIP_INSTALL +
                      f"The notebooks are in notebooks/Chap{n:02d}. The file NN_k_<title>.ipynb is Notebook\n"
                      "N.k of the book and NN_S_exercises.ipynb is Notebook N.S, the solutions of the\n"
                      "exercises of Chapter N. Figures are saved to notebooks/figures. The notebooks of all\n"
                      "chapters are in one ZIP on the website.\n")
            members = [(f"Chap{n:02d}/{fname}", SITE / "notebooks" / home[fname] / fname) for _, _, fname in nbs]
            ch["nb_zip"], ch["nb_zip_size"] = name, write_zip(name, readme, members)
            made.add(name)
    for f in DOWNLOADS.glob(f"{PREFIX}_chapter_*_notebooks.zip"):
        if f.name not in made:
            log(f"  removing stale {f.name}")
            f.unlink()


def build_bib(book):
    files = sorted((book / "references").glob("*.bib"))
    parts = ["% References of the book, in BibTeX format.\n"
             f"% Concatenated from {', '.join(f.name for f in files)}.\n"]
    for f in files:
        parts.append(f"\n% ---- {f.name} ----\n\n" + f.read_text(encoding="utf-8").strip() + "\n")
    text = "".join(parts)
    write_if_changed(SITE / "references.bib", text)
    keys = re.findall(r"^@\w+\s*\{\s*([^,\s]+)", text, re.M)
    dups = sorted({k for k in keys if keys.count(k) > 1})
    return len(keys), dups


# --------------------------------------------------------------------------- page

def esc(s):
    return html.escape(s, quote=True)


def bibtex_escape(s):
    out = []
    for ch in s:
        if ch == "ł":
            out.append("{\\l}")
        elif ch in "\u2019\u2018":
            out.append("'")
        elif ord(ch) > 127:
            d = unicodedata.normalize("NFD", ch)
            rev = {v: k for k, v in ACCENTS.items()}
            if len(d) == 2 and d[1] in rev:
                out.append("{\\%s%s}" % (rev[d[1]], d[0]))
            else:
                out.append(ch)
        else:
            out.append(ch)
    return "".join(out)


def render(ctx):
    t, mode = ctx, ctx["mode"]

    def asset(name):
        return f"preview_downloads/{name}" if mode == "preview" else f"{RELEASE_BASE}{ctx['tag']}/{name}"

    full_url = asset(FULL_PDF)
    vline = f"Version {t['version']}" + (f", {t['date']}" if t["date"] else "")

    def nb_item(num, title, fname, anchor=False):
        chap = t["home"][fname]
        path = f"notebooks/{chap}/{fname}"
        idattr = f' id="nb-{esc(Path(fname).stem)}"' if anchor else ""
        return (f'<li{idattr}><span class="nbt">Notebook {esc(num)} · {esc(title)}</span>'
                f'<span class="nbl"><a href="{COLAB_BASE}{path}">Open in Colab</a>'
                f'<a href="{GITHUB_BLOB}{path}">View on GitHub</a>'
                f'<a href="{path}" download>Download</a></span></li>')

    def zip_link(ch):
        return (f'<a href="{asset(ch["nb_zip"])}">Notebooks of this chapter</a> (ZIP, {human_size(ch["nb_zip_size"])})'
                if ch.get("nb_zip") else "")

    rows = []
    pro = t["prologue"]
    if pro:
        head, _, rest = pro["title"].partition(":")
        npg = pro["end"] - pro["page"] + 1
        rows.append('<section class="part" aria-labelledby="prologue">')
        rows.append(f'<h3 id="prologue">{esc(head.strip())}</h3>')
        rows.append('<ol class="chapters"><li class="chapter" id="chapter-prologue">')
        rows.append(f'<h4><span class="chnum" aria-hidden="true"></span>{esc(rest.strip() or pro["title"])}</h4>')
        rows.append(f'<p class="chmeta"><a href="{asset(pro["file"])}">Prologue PDF</a> '
                    f'({human_size(pro["size"])}, {npg} pages) · '
                    f'<a href="{full_url}#page={pro["pdf_first"]}">page {pro["page"]}</a> of the full book</p>')
        rows.append("</li></ol></section>")
    for part in t["parts"]:
        rows.append(f'<section class="part" aria-labelledby="part-{esc(part["num"])}">')
        rows.append(f'<h3 id="part-{esc(part["num"])}">Part {esc(part["num"])} · {esc(part["title"])}</h3>')
        rows.append('<ol class="chapters">')
        for ch in part["chapters"]:
            n = ch["num"]
            npg = ch["end"] - ch["page"] + 1
            nbs = [x for x in t["nbmap"].get(n, []) if x[2] in t["home"]]
            rows.append(f'<li class="chapter" id="chapter-{n}">')
            rows.append(f'<h4><span class="chnum">{n}</span> {esc(ch["title"])}</h4>')
            rows.append(f'<p class="chmeta"><a href="{asset(ch["file"])}">Chapter PDF</a> '
                        f'({human_size(ch["size"])}, {npg} pages) · '
                        f'<a href="{full_url}#page={ch["pdf_first"]}">page {ch["page"]}</a> of the full book'
                        + (f' · {zip_link(ch)}' if ch.get("nb_zip") else "") + '</p>')
            if nbs:
                rows.append('<ul class="nb">' + "".join(nb_item(*x) for x in nbs) + "</ul>")
            rows.append("</li>")
        rows.append("</ol></section>")
    contents = "\n".join(rows)

    # Notebooks section: every notebook once, under the first chapter that uses it; a chapter
    # that also uses notebooks listed earlier points to them.
    def nb_title(num, title):
        m = re.fullmatch(r"(\d+)\.S", num)  # N.S is the solutions notebook of Chapter N
        return f"Solutions to the exercises of Chapter {m.group(1)}" if m else title

    def join_names(names):
        return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]

    nbrows = []
    for part in t["parts"]:
        for ch in part["chapters"]:
            n = ch["num"]
            nbs = [x for x in t["nbmap"].get(n, []) if x[2] in t["home"]]
            if not nbs:
                continue
            own = [x for x in nbs if t["home"][x[2]] == f"Chap{n:02d}"]
            shared = [x for x in nbs if t["home"][x[2]] != f"Chap{n:02d}"]
            nbrows.append(f'<h3 id="notebooks-chapter-{n}"><span class="chnum">{n}</span> {esc(ch["title"])}</h3>')
            nbrows.append(f'<p class="chmeta">{zip_link(ch)} · <a href="#chapter-{n}">Chapter {n} in the contents</a></p>')
            if own:
                nbrows.append('<ul class="nb">' + "".join(nb_item(num, nb_title(num, ti), f, anchor=True)
                                                          for num, ti, f in own) + "</ul>")
            if shared:
                by_home = {}
                for num, ti, f in shared:
                    by_home.setdefault(int(t["home"][f][4:]), []).append(
                        f'<a href="#nb-{esc(Path(f).stem)}">{esc(num)}</a>')
                groups = [f'Notebook{"s" if len(v) > 1 else ""} {join_names(v)} of Chapter {c}'
                          for c, v in sorted(by_home.items())]
                verb = "is" if len(shared) == 1 else "are"
                nbrows.append(f'<p class="nbalso">{join_names(groups)} {verb} also used in this chapter.</p>')
    notebooks_html = "\n".join(nbrows)

    groups = []
    if t["front"]:
        groups.append(f"the front matter ({join_names(t['front'])})")
    if t["back"]:
        groups.append(f"the back matter ({join_names(t['back'])})")
    only_full = (join_names(groups)[0].upper() + join_names(groups)[1:] + " appear only in the full book.") if groups else ""

    _al = [esc(x) for x in t["author_lines"]]
    if _al:
        _al[0] = f'<a href="{AUTHOR_HOMEPAGE}">{_al[0]}</a>'
    author_html = "<br>".join(_al)
    abstract_html = "\n".join(f"<p>{esc(p)}</p>" for p in t["abstract"])
    meta_desc = esc(t["abstract"][0].split(". ")[0] + ".")

    bib = (f"@book{{{t['bibkey']},\n"
           f"  author    = {{{bibtex_escape(t['author_lines'][0])}}},\n"
           f"  title     = {{{{{bibtex_escape(t['title'])}}}{bibtex_escape(t['subtitle_text'])}}},\n"
           f"  year      = {{2026}},\n"
           f"  edition   = {{Version {t['version']}}},\n"
           f"  url       = {{{SITE_URL}}}\n"
           f"}}")
    write_if_changed(SITE / "CITATION.bib", bib + "\n")
    plain_cite = (f"{esc(t['author_lines'][0])}, <i>{esc(t['title'])}{esc(t['subtitle_text'])}</i>, "
                  f"version {esc(t['version'])} (2026), <a href=\"{SITE_URL}\">{SITE_URL}</a>.")

    pe = t["print_edition"]
    print_links = "\n".join(
        f'<li><a href="{asset(name)}">{esc(label)}</a> <span class="dlmeta">(PDF, '
        + (f'{pe[name][1]} pages, ' if pages else "") + f'{human_size(pe[name][0])})</span></li>'
        for name, label, pages in PRINT_EDITION)

    cov = t["cover_files"]
    cover_links = ""
    if cov:
        links = [f'<a href="{asset(name)}">{kind}</a> ({human_size(cov[name])})'
                 for name, kind in ((COVER_PDF, "PDF"), (COVER_PNG, "PNG")) if name in cov]
        cover_links = (f'\n<p class="coverdl">Cover as {" or ".join(links)}'
                       + ('<br><a href="#on-the-cover">On the cover</a>' if t["designed_cover"] else "") + "</p>")
    cover_alt = ("Front cover of the book, showing the title, the subtitle, the author's name and two line drawings."
                 if t["designed_cover"] else
                 "Title page of the book, showing the title, the author, the affiliation and the abstract.")
    # the contact address is written with character entities, so it is not plain text in the HTML
    mail_ent = "".join(f"&#{ord(c)};" for c in CONTACT_EMAIL)
    href_ent = "".join(f"&#{ord(c)};" for c in "mailto:") + mail_ent

    figs = []
    for name, size in t["maps"].items():
        alt, cap = MAP_TEXT[name]
        figs.append(f'<figure class="map"><a href="{name}"><img src="{name}" width="{size[0]}" height="{size[1]}" '
                    f'loading="lazy" alt="{esc(alt)}"></a><figcaption>{esc(cap)}</figcaption></figure>')
    maps_html = ("\n<section aria-labelledby=\"map\">\n<h2 id=\"map\">Map of the book</h2>\n<div class=\"maps\">\n"
                 + "\n".join(figs) + "\n</div>\n</section>\n") if figs else ""
    map_nav = '<a href="#map">Map of the book</a>' if figs else ""
    cover_note = ("\n<section aria-labelledby=\"on-the-cover\">\n<h2 id=\"on-the-cover\">On the cover</h2>\n"
                  + "\n".join(f"<p>{x}</p>" for x in COVER_NOTE) + "\n</section>\n") if t["designed_cover"] else ""

    pro_txt = "The prologue and each chapter can be downloaded as separate PDFs" if pro else \
        "Each chapter can be downloaded as a separate PDF"
    contents_intro = (f"{pro_txt}, and the page link opens the full book at the first page of the chapter. "
                      "The notebooks of a chapter open in Google Colab without installation, or can be downloaded "
                      "together as one ZIP. Notebook N.k is the k-th notebook of Chapter N and N.S holds the "
                      "solutions of its exercises. "
                      + only_full)

    mode_comment = ("<!-- PREVIEW BUILD: links point to preview_downloads/. "
                    "Run make_site.py --release vX.Y before committing. -->"
                    if mode == "preview" else f"<!-- Release build for {ctx['tag']} -->")

    return f"""<!DOCTYPE html>
<html lang="en">
{mode_comment}
<!-- Generated by make_site.py from the book sources. Edit make_site.py, not this file. -->
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(t['title'])}</title>
<meta name="description" content="{meta_desc}">
<meta name="author" content="{esc(t['author_lines'][0])}">
<meta name="color-scheme" content="light">
<link rel="icon" href="data:,">
<link rel="stylesheet" href="style.css">
</head>
<body>
<a class="skip" href="#main">Skip to main content</a>
<header class="top">
<div class="wrap hero">
<div class="hero-text">
<h1>{esc(t['title'])}</h1>
<p class="subtitle">{"<br>".join(esc(x) for x in t['subtitle'])}</p>
<p class="author">{author_html}</p>
<p class="profiles"><a href="{AUTHOR_HOMEPAGE}">Personal page</a> · <a href="{AUTHOR_UNIPAGE}">Group page</a> · <a href="{AUTHOR_GITHUB}">GitHub</a>{(' · <a href="https://orcid.org/' + AUTHOR_ORCID + '">ORCID ' + AUTHOR_ORCID + '</a>') if AUTHOR_ORCID else ""}</p>
</div>
<div class="coverbox">
<img class="cover" src="cover.webp" width="{t['cover_size'][0]}" height="{t['cover_size'][1]}"
 alt="{esc(cover_alt)}">{cover_links}
</div>
</div>
<nav class="wrap toc" aria-label="Sections of this page">
<a href="#cite">How to cite</a>{map_nav}<a href="#contents">Contents</a><a href="#notebooks">Notebooks</a><a href="#self-study">Self-study</a><a href="#teachers">For teachers</a><a href="#errata">Errata and contact</a><a href="#license">License</a>
</nav>
</header>

<main id="main" class="wrap">
<section aria-labelledby="abstract">
<h2 id="abstract">Abstract</h2>
{abstract_html}
</section>

<section class="dl" aria-labelledby="downloads">
<h2 id="downloads">Downloads</h2>
<div class="dlgroups">
<div class="dlgroup">
<h3>Read on screen</h3>
<p>The full book in one A4 file, with linked contents, cross-references and citations.</p>
<a class="btn primary" href="{full_url}"><span class="bt">Full book (PDF)</span><span class="bs">A4, {t['full_pages']} pages, {human_size(t['full_size'])} · {esc(vline)}</span></a>
</div>
<div class="dlgroup">
<h3>Print at home</h3>
<p>The same book with two pages side by side on each landscape A4 sheet side, which halves the paper needed on an ordinary printer.</p>
<a class="btn" href="{asset(PRINT_PDF)}"><span class="bt">A4, two pages per sheet (PDF)</span><span class="bs">{t['print_pages']} pages, {human_size(t['print_size'])}</span></a>
</div>
<div class="dlgroup">
<h3>Print as a book</h3>
<p>Two volumes of 189 × 246&nbsp;mm for a print shop or a bookbinder. The bookbinder note lists the paper, the spine widths and the binding.</p>
<ul class="dllist">
{print_links}
</ul>
</div>
</div>
<nav class="downloads" aria-label="Notebooks and errata">
<a class="btn" href="{asset(NB_ZIP)}"><span class="bt">All notebooks (ZIP)</span><span class="bs">{t['n_notebooks']} notebooks and requirements.txt · {human_size(t['zip_size'])}</span></a>
<a class="btn" href="#errata"><span class="bt">Errata</span><span class="bs">Corrections to version {esc(t['version'])}</span></a>
</nav>
</section>

<section aria-labelledby="cite">
<h2 id="cite">How to cite this book</h2>
<p class="cite">{plain_cite}</p>
<p>BibTeX entry for version {esc(t['version'])}, also as the file <a href="CITATION.bib">CITATION.bib</a>. The file <a href="CITATION.cff">CITATION.cff</a> gives the same data in the Citation File Format, which GitHub shows as &ldquo;Cite this repository&rdquo;.</p>
<pre class="bib"><code>{esc(bib)}</code></pre>
</section>

{cover_note}{maps_html}
<section aria-labelledby="contents">
<h2 id="contents">Contents</h2>
<p>{esc(contents_intro.strip())}</p>
{contents}
</section>

<section aria-labelledby="notebooks">
<h2 id="notebooks">Notebooks</h2>
<p>The companion notebooks are listed by chapter. Each opens in Google Colab, which runs in the browser and needs no installation, and can be viewed on GitHub or downloaded. A notebook used in several chapters is listed under the first of them, and the ZIP of every chapter contains all notebooks it uses.</p>
<p class="chmeta allnb"><a href="{asset(NB_ZIP)}">All notebooks</a> (ZIP, {human_size(t['zip_size'])}, {t['n_notebooks']} notebooks and requirements.txt)</p>
{notebooks_html}
</section>

<section aria-labelledby="self-study">
<h2 id="self-study">Self-study</h2>
<p>The book assumes calculus, linear algebra and elementary probability, and no earlier course in physics. The preface of the full book contains a map of the parts with suggested routes through them.</p>
<h3>Notebooks in Colab</h3>
<p>The link Open in Colab starts a notebook in Google Colab, which runs in the browser with a Google account and needs no installation.</p>
<h3>Notebooks on a computer</h3>
<p>The ZIP of all notebooks contains every notebook grouped by chapter and the file requirements.txt. After extracting it, install the dependencies and start JupyterLab from the extracted folder with</p>
<pre><code>python -m pip install -r requirements.txt
jupyter lab</code></pre>
<p>The notebooks use Python&nbsp;3 with NumPy, SciPy, SymPy and Matplotlib. All calculations run on the CPU and need no graphics card. Figures are saved to the folder notebooks/figures.</p>
<h3>Exercises</h3>
<p>Every chapter closes with exercises followed by full solutions. The <a href="#notebooks">solutions notebook of each chapter</a> carries out the same derivations with SymPy next to the NumPy calculations.</p>
</section>

<section aria-labelledby="teachers">
<h2 id="teachers">For teachers</h2>
<ul class="plain">
<!-- TODO(author): add the ZIP of all figures (PDF and PNG) as a release asset and link it here. -->
<li>All figures of the book as PDF and PNG files (ZIP), to be added.</li>
<li><a href="references.bib">References of the book in BibTeX format</a> ({t['n_refs']} entries, {human_size(t['bib_size'])}).</li>
<li>The chapter PDFs in the contents above can be handed out separately.</li>
</ul>
</section>

<section aria-labelledby="errata">
<h2 id="errata">Errata and contact</h2>
<h3>Errata for version {esc(t['version'])}</h3>
<!-- Errata list: add one <li> per correction, newest first, as
     <li><time datetime="YYYY-MM-DD">DD Month YYYY</time>. Page N, Eq. (x.y). Correction.</li> -->
<p>No corrections have been reported for version {esc(t['version'])}.</p>
<p>The changes between released versions are listed in the <a href="CHANGELOG.md">changelog</a>, and every earlier version stays available on the <a href="{REPO_URL}/releases">releases page</a>.</p>
<h3>Contact</h3>
<p>The author can be contacted by e-mail at <a href="{href_ent}">{mail_ent}</a>. The author's other courses and work are listed on <a href="{AUTHOR_HOMEPAGE}">the author's homepage</a>.</p>
</section>

<section aria-labelledby="license">
<h2 id="license">License</h2>
<p>The book, its text, figures and PDF files, is licensed under the <a href="https://creativecommons.org/licenses/by-nc-sa/4.0/">Creative Commons Attribution&ndash;NonCommercial&ndash;ShareAlike 4.0 International License (CC&nbsp;BY-NC-SA&nbsp;4.0)</a>. It may be shared, printed and translated for non-commercial use with credit to the author, and adaptations carry the same license. Commercial rights are reserved by the author.</p>
<p>The notebooks and code are licensed under the <a href="LICENSE">MIT License</a>.</p>
</section>
</main>

<footer class="wrap foot">
<p>{esc(t['title'])} · {esc(vline)} · <a href="{REPO_URL}">Source on GitHub</a></p>
</footer>
</body>
</html>
"""


# --------------------------------------------------------------------------- static files

GITIGNORE = """# PDFs and the notebooks ZIP are release assets, not part of the repository
preview_downloads/
# figures written by the notebooks
notebooks/figures/*
!notebooks/figures/.gitkeep
.ipynb_checkpoints/
__pycache__/
*.pyc
"""

AUTHOR_HOMEPAGE = "https://marcinplodzien.github.io/"
AUTHOR_GITHUB = "https://github.com/MarcinPlodzien"
AUTHOR_UNIPAGE = "https://chaos.if.uj.edu.pl/marcinplodzien/"
AUTHOR_ORCID = "0000-0002-0835-1644"  # shown with the ORCID iD link; empty string hides it

# "On the cover", after the note "About the cover" on the back of the title page (frontmatter/preface.tex)
COVER_NOTE = [
    "The upper part of the cover shows orbits of the standard map for the pulse strength <i>K</i>&nbsp;=&nbsp;1. "
    "The map describes a pendulum kicked at regular intervals, which Chapter&nbsp;1 uses as the first example of "
    "chaos in classical mechanics. The closed curves around the central island belong to regular motion, and the "
    "grainy region around them is filled by chaotic orbits.",
    "The lower part shows the Wigner function of a cat state with <i>&alpha;</i>&nbsp;=&nbsp;3, a superposition of "
    "two coherent states of one mode of light (Chapter&nbsp;19). Its two outer lobes are the two coherent states. "
    "Between them lie fringes, drawn in red, in which the function takes negative values. These fringes come from "
    "the interference of the two components, which no classical probability distribution can show.",
    "The cover thus goes from the classical motion of Chapter&nbsp;1 to the quantum light of Chapter&nbsp;19, and "
    "both images were computed with the methods of the book.",
]

# alt text and caption of the maps in the section "Map of the book"
MAP_TEXT = {
    "map.webp": (
        "Self-study map of the book. Classical physics leads to a single quantum particle, the common start. From "
        "there one route goes through bands and interacting particles to spin systems, and the other through atoms "
        "and field modes to quantum optics. Each box names its part and chapters.",
        "Routes through the book, from the preface. After classical physics and a single quantum particle, one "
        "route leads through bands and interacting particles to spin systems, and the other through atoms and field "
        "modes to quantum optics."),
    "route_map.webp": (
        "The five parts and twenty chapters of the book drawn as stations on one line, which branches at the end "
        "into simulation, computation, metrology and communication.",
        "The five parts and twenty chapters as stations of one line, which ends in the four directions of the "
        "second quantum revolution, quantum simulation, computation, metrology and communication."),
}
# Shown only on the page, in the errata section, written with HTML character entities.
# publish_site.sh allows exactly this address and stops on any other e-mail-like string.
CONTACT_EMAIL = "marcin.plodzien" + "@" + "uj.edu.pl"

LICENSE_TEXT = """Copyright (c) 2026 Marcin Płodzień

The book "The Physics Behind the Second Quantum Revolution" (its text, figures and
PDF files) is licensed under the Creative Commons Attribution-NonCommercial-ShareAlike
4.0 International License (CC BY-NC-SA 4.0):
https://creativecommons.org/licenses/by-nc-sa/4.0/
Commercial rights are reserved by the author.

The notebooks, builder scripts and website code in this repository are licensed under
the MIT License:

MIT License

Copyright (c) 2026 Marcin Płodzień

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""


def citation_cff(t):
    family, given = t["author_lines"][0].split()[-1], " ".join(t["author_lines"][0].split()[:-1])
    affil = ", ".join(x for x in t["author_lines"][1:3]) if len(t["author_lines"]) > 1 else ""
    q = lambda s: '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    author = (f"  - family-names: {q(family)}\n    given-names: {q(given)}\n    website: {q(AUTHOR_HOMEPAGE)}\n"
              + (f"    orcid: {q('https://orcid.org/' + AUTHOR_ORCID)}\n" if AUTHOR_ORCID else "")
              + (f"    affiliation: {q(affil)}\n" if affil else ""))
    return (
        "# Generated by make_site.py from the book sources.\n"
        "cff-version: 1.2.0\n"
        'message: "If you use this book, please cite it as below."\n'
        f"title: {q(t['title'] + t['subtitle_text'])}\n"
        f"version: {q(t['version'])}\n"
        "authors:\n" + author +
        f"url: {q(SITE_URL)}\n"
        f"repository-code: {q(REPO_URL)}\n"
        "license:\n  - CC-BY-NC-SA-4.0\n  - MIT\n"
                "preferred-citation:\n"
        "  type: book\n"
        f"  title: {q(t['title'] + t['subtitle_text'])}\n"
        "  authors:\n" + "\n".join("  " + ln for ln in author.rstrip("\n").split("\n")) + "\n"
        "  year: 2026\n"
        f"  edition: {q('Version ' + t['version'])}\n"
        f"  url: {q(SITE_URL)}\n"
    )


def readme(t):
    return f"""# {t['title']}

{chr(10).join('*' + x + '*  ' for x in t['subtitle'])}

{t['author_lines'][0]}

Website: {SITE_URL}

{(chr(10) * 2).join(t['abstract'])}

The book is distributed as a PDF. The website links the full book, the cover, a PDF of the
prologue and of every chapter, an A4 version with two pages per sheet for printing at home,
a two-volume edition with covers and bookbinder notes for printing as a book, and the companion
notebooks, one by one, as a ZIP per chapter and as one ZIP of all notebooks. The PDFs and the ZIPs are
attached to the [GitHub releases]({REPO_URL}/releases) of this repository.

## Notebooks

The notebooks are in `notebooks/ChapNN/`, grouped by the first chapter that uses them. A
notebook used by several chapters is stored once and keeps the number of the first chapter
that uses it. The file `06_1_<title>.ipynb` is Notebook 6.1 of the book and
`06_S_exercises.ipynb` is Notebook 6.S, the solutions of the exercises of Chapter 6.

Each notebook can be opened in Google Colab from the website. To run the notebooks on a
computer (CPU only), install the dependencies and start JupyterLab from the top folder of the
repository or of the extracted ZIP:

```
python -m pip install -r requirements.txt
jupyter lab
```

The notebooks save their figures to `notebooks/figures/`.

## Rebuilding the website

`make_site.py` writes `index.html`, `cover.webp`, `references.bib`, `requirements.txt`,
`CITATION.cff` and the notebook folders from the book sources, which it only reads. It expects
the book folder next to this repository (`../book_version_1`, or `--book PATH`) and needs
Python 3 with Pillow, poppler-utils and Ghostscript.

```
python make_site.py --preview        # local preview, open index.html from disk
python make_site.py --release v1.0   # links to the assets of release v1.0
python check_links.py                # every local link of index.html resolves
```

Both modes write the release assets into `preview_downloads/` (not in git), namely the full
PDF, the A4 print version, the two-volume print edition with covers and bookbinder notes, the
prologue PDF, one PDF per chapter, the cover as PDF and PNG, one notebook ZIP per chapter and
the ZIP of all notebooks. For a release, run
`--release vX.Y`, commit, create the release `vX.Y` on GitHub and upload every file of
`preview_downloads/` to it. Do not commit a preview build of `index.html`.

## License

The book (text, figures, PDF files) is licensed under CC BY-NC-SA 4.0,
https://creativecommons.org/licenses/by-nc-sa/4.0/. Commercial rights are reserved by the author.
The notebooks and code are licensed under the MIT License. See `LICENSE`.

Author: Marcin Płodzień, https://marcinplodzien.github.io/
"""


# --------------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--preview", action="store_true", help="links to local files in preview_downloads/")
    g.add_argument("--release", metavar="TAG", help="links to the GitHub release TAG, e.g. v1.0")
    ap.add_argument("--book", type=Path, default=DEFAULT_BOOK, help="book folder (read only)")
    args = ap.parse_args()
    book = args.book.resolve()

    title, subtitle, author_lines = read_title_author(book)
    abstract, version, date = read_title_page(book)
    mode = "preview" if args.preview else "release"
    tag = args.release or (f"v{version}" if "." in version else f"v{version}.0")
    log(f"Title: {title}\nVersion: {version} ({date}); mode: {mode}" + ("" if args.preview else f", tag {tag}"))

    aux, entries = read_toc(book)
    full = book / "book.pdf"
    npages = pdf_pages(full)
    offset = find_offset(full, entries)
    log(f"TOC from {aux.relative_to(book)}; PDF page = printed page + {offset} (checked on every part and chapter start)")
    parts, front, back, prologue = build_structure(entries, offset, npages)
    if prologue:
        log(f"Prologue: '{prologue['title']}', pages {prologue['page']}-{prologue['end']}")
    else:
        log("No prologue in the table of contents; the page lists the parts only")

    manifest = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}
    build_downloads(book, parts, prologue, manifest)
    print_edition = build_print_edition(book)
    cover_files = build_cover_downloads()

    nbmap = read_notebook_map(book)
    home, missing, unlisted = copy_notebooks(book, nbmap)
    copy_if_changed(book / "requirements.txt", SITE / "requirements.txt")
    if (book / "CHANGELOG.md").exists():
        copy_if_changed(book / "CHANGELOG.md", SITE / "CHANGELOG.md")
    zip_size = build_zip(home)
    build_chapter_zips(parts, nbmap, home)
    n_refs, dups = build_bib(book)

    designed = COVER_DIR / "cover_front.png"
    cover_src = designed if designed.exists() else full
    if manifest.get("cover_from") != file_id(cover_src) or not (SITE / "cover.webp").exists() or "cover_size" not in manifest:
        if designed.exists():
            from PIL import Image
            im = Image.open(designed).convert("RGB")
            w = 560
            im = im.resize((w, round(im.height * w / im.width)), Image.LANCZOS)
            q = 82
            while True:
                im.save(SITE / "cover.webp", "WEBP", quality=q, method=6)
                if (SITE / "cover.webp").stat().st_size <= 120_000 or q <= 50:
                    break
                q -= 6
            manifest["cover_size"] = [im.width, im.height]
            log(f"cover.webp from the designed cover ({(SITE / 'cover.webp').stat().st_size // 1000} kB, quality {q})")
        else:
            manifest["cover_size"] = list(make_cover(full, SITE / "cover.webp"))
        manifest["cover_from"] = file_id(cover_src)
    # maps of the book: the self-study map cropped from book.pdf, and the route-map cover concept
    maps = {}
    if manifest.get("map_from") != file_id(full) or not (SITE / "map.webp").exists():
        size = make_map(full, offset + 1, SITE / "map.webp")
        manifest["map_size"] = list(size) if size else None
        manifest["map_from"] = file_id(full)
        if size:
            log(f"map.webp from the self-study map in book.pdf ({(SITE / 'map.webp').stat().st_size // 1000} kB)")
    if manifest.get("map_size") and (SITE / "map.webp").exists():
        maps["map.webp"] = manifest["map_size"]
    else:
        log("NOTE: no self-study map found in the front matter of book.pdf; the map is left out")
        (SITE / "map.webp").unlink(missing_ok=True)
    if ROUTE_MAP_SRC.exists():
        if manifest.get("route_from") != file_id(ROUTE_MAP_SRC) or not (SITE / "route_map.webp").exists():
            manifest["route_size"] = list(make_route_map(ROUTE_MAP_SRC, SITE / "route_map.webp"))
            manifest["route_from"] = file_id(ROUTE_MAP_SRC)
        maps["route_map.webp"] = manifest["route_size"]
    else:
        (SITE / "route_map.webp").unlink(missing_ok=True)
    write_if_changed(MANIFEST, json.dumps(manifest, indent=1, sort_keys=True))
    if any("@" in ln for ln in page_lines(full, 1)):
        log("WARNING: the title page of book.pdf shows an e-mail address, so the cover image and the PDFs "
            "show it too. Recompile book.pdf and run make_site.py again.")
    if title not in " ".join(page_lines(full, 1)).replace("\u2019", "'") or not all(
            x.replace("\u2019", "'") in " ".join(page_lines(full, 1)).replace("\u2019", "'") for x in subtitle):
        log("WARNING: the title page of book.pdf does not match the title and subtitle in preamble.tex. "
            "book.pdf is older than the sources; recompile it and run make_site.py again.")

    ctx = dict(mode=mode, tag=tag, title=title, subtitle=subtitle, author_lines=author_lines,
               subtitle_text=(": " + ". ".join(subtitle)) if subtitle else "",
               abstract=abstract, version=version, date=date, parts=parts, front=front, back=back,
               prologue=prologue, cover_files=cover_files, maps=maps, designed_cover=designed.exists(),
               nbmap=nbmap, home=home, n_notebooks=len(home), zip_size=zip_size,
               full_size=full.stat().st_size, print_size=(book / "book_A4_2up.pdf").stat().st_size,
               full_pages=npages, print_pages=pdf_pages(book / "book_A4_2up.pdf"),
               print_edition=print_edition,
               n_refs=n_refs, bib_size=(SITE / "references.bib").stat().st_size,
               cover_size=manifest["cover_size"],
               bibkey="Plodzien2026" if author_lines[0].endswith("Płodzień") else "book2026")
    changed = write_if_changed(SITE / "index.html", render(ctx))
    write_if_changed(SITE / "CITATION.cff", citation_cff(ctx))
    write_if_changed(SITE / ".nojekyll", "")
    for name, text in (("README.md", readme(ctx)), ("LICENSE", LICENSE_TEXT), (".gitignore", GITIGNORE)):
        if not (SITE / name).exists():
            write_if_changed(SITE / name, text)

    log(f"index.html {'written' if changed else 'unchanged'}; "
        f"{sum(len(p['chapters']) for p in parts)} chapters, {len(home)} notebooks, {n_refs} references")
    if missing:
        log("WARNING: listed in NOTEBOOKS.md but missing in the book: " + ", ".join(missing))
    if unlisted:
        log("NOTE: notebooks in the book folder not listed in NOTEBOOKS.md (not published): " + ", ".join(unlisted))
    if dups:
        log("WARNING: duplicate BibTeX keys in references.bib: " + ", ".join(dups))

    sys.dont_write_bytecode = True
    import check_links
    ok = check_links.check(SITE / "index.html", verbose=True)
    if mode == "release":
        log(f"Upload every file of {DOWNLOADS.name}/ to the GitHub release {tag}.")
    log(f"{DOWNLOADS.name}/: " + ", ".join(sorted(f.name for f in DOWNLOADS.iterdir() if not f.name.startswith("."))))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
