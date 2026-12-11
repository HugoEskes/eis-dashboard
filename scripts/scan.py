# /// script
# requires-python = ">=3.11"
# dependencies = ["pypdf>=4"]
# ///
"""Scan downloaded EIS PDFs for field keywords.

Put the PDFs for an EIS in inbox/<CEQ number>/ (subfolders are fine), then:

    uv run scripts/scan.py            # scan EISs that have no results yet
    uv run scripts/scan.py 20260151   # (re)scan specific EISs
    uv run scripts/scan.py --all      # rescan everything in inbox/ (after editing fields.toml)

Results go to data/scans.json. The PDFs themselves stay local (inbox/ is
git-ignored): only counts, page numbers and short snippets are published.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import re
import sys
import tomllib
from collections import Counter, defaultdict
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent.parent
INBOX = ROOT / "inbox"
FIELDS = ROOT / "fields.toml"
SCANS = ROOT / "data" / "scans.json"

SNIPPETS_PER_FIELD = 3
SNIPPET_CHARS = 110
TOP_PAGES = 12  # pages listed per field, densest first

logging.getLogger("pypdf").setLevel(logging.ERROR)  # malformed PDFs are common


def load_fields() -> dict[str, dict]:
    cfg = tomllib.loads(FIELDS.read_text(encoding="utf-8"))["fields"]
    out = {}
    for key, f in cfg.items():
        terms = sorted(set(f["terms"]), key=len, reverse=True)
        # Whole-word, case-insensitive; allow a plural "s"/"es"; acronyms
        # (all caps) stay case-sensitive so "DEM" does not match "dem".
        parts = []
        for t in terms:
            body = r"\s+".join(map(re.escape, t.split()))
            parts.append(body if not t.isupper() else f"(?-i:{body})")
        rx = re.compile(r"(?<![\w-])(" + "|".join(parts) + r")(?:e?s)?(?![\w-])", re.I)
        out[key] = {"label": f.get("label", key), "min_hits": int(f.get("min_hits", 10)),
                    "rx": rx, "terms": terms}
    return out


def canonical(match: str, terms: list[str]) -> str:
    m = re.sub(r"\s+", " ", match).lower()
    for t in terms:
        tl = t.lower()
        if m == tl or m in (tl + "s", tl + "es"):
            return t
    return match


def snippet(text: str, start: int, end: int) -> str:
    half = SNIPPET_CHARS // 2
    a, b = max(0, start - half), min(len(text), end + half)
    s = re.sub(r"\s+", " ", text[a:b]).strip()
    return ("…" if a else "") + s + ("…" if b < len(text) else "")


def pdf_pages(path: Path):
    try:
        reader = PdfReader(str(path))
    except Exception as e:
        print(f"  ! cannot open {path.name}: {e}", file=sys.stderr)
        return
    for i, page in enumerate(reader.pages, 1):
        try:
            yield i, page.extract_text() or ""
        except Exception:
            yield i, ""


def scan_eis(folder: Path, fields: dict[str, dict]) -> dict:
    pdfs = sorted(folder.rglob("*.pdf"), key=lambda p: str(p).lower())
    totals = Counter()
    terms = defaultdict(Counter)
    pages = defaultdict(list)          # field -> [(hits, doc, page)]
    snippets = defaultdict(list)
    n_pages = empty_pages = 0
    docs = []

    for pdf in pdfs:
        doc = str(pdf.relative_to(folder))
        doc_pages = 0
        for pno, text in pdf_pages(pdf):
            doc_pages += 1
            if len(text.strip()) < 20:
                empty_pages += 1
                continue
            for key, f in fields.items():
                ms = list(f["rx"].finditer(text))
                if not ms:
                    continue
                totals[key] += len(ms)
                pages[key].append((len(ms), doc, pno))
                for m in ms:
                    terms[key][canonical(m[1], f["terms"])] += 1
                if len(snippets[key]) < SNIPPETS_PER_FIELD * 4:
                    m = ms[0]
                    snippets[key].append((len(ms), doc, pno, snippet(text, m.start(), m.end())))
        n_pages += doc_pages
        docs.append({"name": doc, "pages": doc_pages})
        print(f"  {doc}: {doc_pages} pages")

    result = {}
    for key, f in fields.items():
        if totals[key] < f["min_hits"]:
            continue
        top = sorted(pages[key], key=lambda x: -x[0])[:TOP_PAGES]
        snips = sorted(snippets[key], key=lambda x: -x[0])[:SNIPPETS_PER_FIELD]
        result[key] = {
            "label": f["label"],
            "hits": totals[key],
            "pages_with_hits": len(pages[key]),
            "top_terms": terms[key].most_common(6),
            "top_pages": [{"doc": d, "page": p, "hits": h} for h, d, p in top],
            "snippets": [{"doc": d, "page": p, "text": t} for _, d, p, t in snips],
        }
    ranked = dict(sorted(result.items(), key=lambda kv: -kv[1]["hits"]))
    return {
        "scanned": dt.date.today().isoformat(),
        "documents": docs,
        "pages": n_pages,
        "pages_without_text": empty_pages,  # scanned images: would need OCR
        "fields": ranked,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ceq", nargs="*", help="CEQ numbers to scan (default: unscanned ones)")
    ap.add_argument("--all", action="store_true", help="rescan every folder in inbox/")
    args = ap.parse_args()

    fields = load_fields()
    scans = json.loads(SCANS.read_text(encoding="utf-8")) if SCANS.exists() else {}
    INBOX.mkdir(exist_ok=True)
    folders = {p.name: p for p in INBOX.iterdir() if p.is_dir() and any(p.rglob("*.pdf"))}

    if args.ceq:
        missing = [c for c in args.ceq if c not in folders]
        if missing:
            print(f"no PDFs in inbox/ for: {', '.join(missing)}", file=sys.stderr)
        todo = [c for c in args.ceq if c in folders]
    elif args.all:
        todo = sorted(folders)
    else:
        todo = sorted(c for c in folders if c not in scans)

    if not todo:
        print("nothing to scan (put PDFs in inbox/<CEQ number>/)")
        return 0
    for ceq in todo:
        print(f"{ceq}:")
        scans[ceq] = scan_eis(folders[ceq], fields)
        tagged = ", ".join(f"{v['label']} ({v['hits']})" for v in scans[ceq]["fields"].values())
        print(f"  -> {tagged or 'no field above its threshold'}")
        if scans[ceq]["pages_without_text"]:
            print(f"  ! {scans[ceq]['pages_without_text']} pages had no extractable text "
                  "(scanned images?)")

    SCANS.parent.mkdir(exist_ok=True)
    SCANS.write_text(json.dumps(dict(sorted(scans.items())), indent=1, ensure_ascii=False),
                     encoding="utf-8")
    print(f"\nwrote {SCANS.relative_to(ROOT)}. Commit and push it to update the site.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
