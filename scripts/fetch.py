"""Fetch the EIS documents currently open for comment from EPA's e-NEPA database.

Writes:
  data/open.json      every EIS currently open for comment, with detail-page fields
  data/seen.json      CEQ number -> date first seen (drives the "New" badge)

The GitHub issues for new EISs are opened by sync_issues.py, from data/open.json.

Standard library only, so the GitHub Actions job needs no installs.
Run:  python scripts/fetch.py
"""

from __future__ import annotations

import datetime as dt
import html
import http.cookiejar
import json
import re
import sys
import time
import unicodedata
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

BASE = "https://cdxapps.epa.gov/cdx-enepa-II/public/action/eis"
SEARCH = BASE + "/search?search=&commonSearch=openComment"
DETAILS = BASE + "/details?eisId={}"
USER_AGENT = "eis-dashboard/1.0 (daily open-comment tracker)"
PAUSE_SECONDS = 2.0  # between detail-page requests: be gentle with EPA's server
TIMEOUT = 60

# Codes in the state field that are not places on the map.
NON_STATE = {"NAT": "National", "PRO": "Programmatic", "REG": "Regional",
             "TT": "Tribal", "Other": "Other", "Multi": "Multiple"}


def opener() -> urllib.request.OpenerDirector:
    op = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    op.addheaders = [("User-Agent", USER_AGENT)]
    return op


def get(op: urllib.request.OpenerDirector, url: str) -> str:
    last: Exception | None = None
    for attempt in range(3):
        try:
            with op.open(url, timeout=TIMEOUT) as r:
                raw = r.read()
            try:
                return raw.decode("utf-8")
            except UnicodeDecodeError:
                return raw.decode("latin-1")
        except Exception as e:  # network hiccups: retry a couple of times
            last = e
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"GET {url} failed: {last}")


def fix_mojibake(s: str) -> str:
    """Repair UTF-8 text that was decoded as Windows-1252 before EPA stored it
    (e.g. an en dash shown as 'â€“'). Left unchanged if the repair fails."""
    if "â€" not in unicodedata.normalize("NFC", s):
        return s
    try:
        return unicodedata.normalize("NFC", s).encode("cp1252").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return s


def clean(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s)
    return fix_mojibake(re.sub(r"\s+", " ", html.unescape(s)).strip())


def us_date(s: str) -> str | None:
    """'12/04/2026' -> '2026-12-04'."""
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", s.strip())
    return f"{m[3]}-{m[1]}-{m[2]}" if m else None


# --- search results ---------------------------------------------------------

ROW = re.compile(r"<tr class=\"(?:odd|even)\">(.*?)</tr>", re.S)
CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S)


def parse_search(page: str) -> tuple[list[dict], int]:
    m = re.search(r"([\d,]+|One) items? found", page)
    if m:
        total = 1 if m[1] == "One" else int(m[1].replace(",", ""))
    elif "No items found" in page or "Nothing found to display" in page:
        total = 0
    else:
        raise RuntimeError("search page has no result banner; the site may have changed")
    rows = []
    for tr in ROW.findall(page):
        cells = CELL.findall(tr)
        idm = re.search(r"eisId=(\d+)", tr)
        if len(cells) < 9 or not idm:
            continue
        rows.append({
            "eis_id": idm[1],
            "title": clean(cells[0]),
            "ceq": clean(cells[1]),
            "type": clean(cells[2]),
            "epa_comment_letter_date": us_date(clean(cells[3])),
            "federal_register_date": us_date(clean(cells[4])),
            "uid": clean(cells[5]),
            "lead_agency": clean(cells[6]),
            "cooperating_agencies": clean(cells[7]),
            "state_raw": clean(cells[8]),
        })
    return rows, total


def fetch_open(op) -> list[dict]:
    page = get(op, SEARCH)
    rows, total = parse_search(page)
    n = 2
    while len(rows) < total and n < 50:  # paginate if EPA ever splits the list
        more, _ = parse_search(get(op, f"{SEARCH}&d-446779-p={n}"))
        if not more:
            break
        rows += more
        n += 1
    if len(rows) != total:
        print(f"warning: banner says {total} items, parsed {len(rows)}", file=sys.stderr)
    return rows


# --- detail page ------------------------------------------------------------

FIELD = re.compile(r"<h4[^>]*>(.*?)</h4>(.*?)</div>", re.S)
DOC = re.compile(
    r"startDownload\('downloadAttachment',\s*'(\d+)'\)\">(.*?)</a>\s*"
    r"(?:\((\d+)\s*pp,\s*([\d.]+)\s*K\))?", re.S)


def iso(s: str) -> str | None:
    m = re.search(r"\d{4}-\d{2}-\d{2}", s)
    return m[0] if m else None


def parse_details(page: str) -> dict:
    f = {clean(k).rstrip(":"): clean(v) for k, v in FIELD.findall(page)}
    states = [s.strip() for s in f.get("State or Territory", "").split("-") if s.strip()]
    docs = []
    for att, name, pages, kb in DOC.findall(page):
        docs.append({"name": clean(name),
                     "pages": int(pages) if pages else None,
                     "mb": round(float(kb) / 1024, 1) if kb else None})
    rating = f.get("Rating (if Draft EIS)", "")
    return {
        "comment_due": iso(f.get("EIS Comment Due/ Review Period Date", "")),
        "amended_notice_date": iso(f.get("Amended Notice Date", "")),
        "amended_notice": f.get("Amended Notice") or None,
        "supplemental_info": f.get("Supplemental Information") or None,
        "noi_date": iso(f.get("Issuance of Notice of Intent to Prepare an EIS", "")),
        "contact_name": f.get("Contact Name") or None,
        "contact_phone": f.get("Contact Phone") or None,
        "states": states,
        "documents": docs,
        "rating": None if rating.startswith("As of October 2018") else (rating or None),
    }


# --- main -------------------------------------------------------------------

def load(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def issue_title(e: dict) -> str:
    return f"New EIS open for comment: {e['ceq']} - {e['title']}"


def issue_body(e: dict) -> str:
    url = DETAILS.format(e["eis_id"])
    pages = sum(d["pages"] or 0 for d in e["documents"])
    docs = "\n".join(f"- [ ] {d['name']}" + (f" ({d['pages']} pp)" if d["pages"] else "")
                     for d in e["documents"]) or "- (no documents listed yet)"
    return (
        f"**{e['title']}**\n\n"
        f"| | |\n|---|---|\n"
        f"| CEQ number | {e['ceq']} |\n"
        f"| Type | {e['type']} |\n"
        f"| Lead agency | {e['lead_agency']} |\n"
        f"| State(s) | {', '.join(e['states']) or e['state_raw']} |\n"
        f"| Federal Register | {e['federal_register_date'] or '-'} |\n"
        f"| **Comments due** | **{e['comment_due'] or 'not stated'}** |\n\n"
        f"**EPA page:** {url}\n\n"
        f"### To do\n"
        f"1. Open the EPA page, tick the check box, and download the PDFs "
        f"({len(e['documents'])} files, {pages} pages):\n{docs}\n"
        f"2. Put them in `inbox/{e['ceq']}/`\n"
        f"3. Run `uv run scripts/scan.py`, then commit and push `data/scans.json`.\n\n"
        f"This issue closes itself once the scan is pushed, or when the comment "
        f"period ends.\n"
    )


def main() -> int:
    DATA.mkdir(exist_ok=True)
    previous = {e["ceq"]: e for e in load(DATA / "open.json", {}).get("eis", [])}
    seen: dict[str, str] = load(DATA / "seen.json", {})
    today = dt.date.today().isoformat()

    op = opener()
    rows = fetch_open(op)
    out = []
    for i, row in enumerate(rows):
        if i:
            time.sleep(PAUSE_SECONDS)
        try:
            det = parse_details(get(op, DETAILS.format(row["eis_id"])))
        except Exception as e:
            old = previous.get(row["ceq"])
            if not old:
                print(f"warning: details for {row['ceq']} failed: {e}", file=sys.stderr)
            det = {k: v for k, v in (old or {}).items() if k not in row} or parse_details("")
        if not det["states"]:
            det["states"] = [s.strip() for s in row["state_raw"].split("-") if s.strip()]
        rec = {**row, **det, "epa_url": DETAILS.format(row["eis_id"])}
        rec["map_states"] = [s for s in rec["states"] if s not in NON_STATE and len(s) == 2]
        rec["scope"] = [NON_STATE[s] for s in rec["states"] if s in NON_STATE]
        rec["first_seen"] = seen.get(row["ceq"], today)
        out.append(rec)

    out.sort(key=lambda e: (e["comment_due"] or "9999", e["title"]))
    new = [e for e in out if e["ceq"] not in seen]
    for e in new:
        seen[e["ceq"]] = today

    (DATA / "open.json").write_text(json.dumps(
        {"updated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
         "source": SEARCH, "eis": out}, indent=1), encoding="utf-8")
    (DATA / "seen.json").write_text(json.dumps(dict(sorted(seen.items())), indent=1),
                                    encoding="utf-8")

    print(f"{len(out)} open for comment, {len(new)} new")
    return 0


if __name__ == "__main__":
    sys.exit(main())
