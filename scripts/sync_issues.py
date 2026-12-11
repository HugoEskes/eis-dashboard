"""Keep one GitHub issue per EIS that still needs its PDFs downloaded and scanned.

- opens an issue for every EIS in data/open.json that has no scan results and
  has never had an issue (so a day on which issue creation failed is caught up
  on the next run);
- closes an open issue once data/scans.json has results for its EIS,
  or once the EIS is no longer open for comment.

Uses the GitHub CLI (`gh`), which is preinstalled on Actions runners and reads
GH_TOKEN from the environment.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch import issue_body, issue_title  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LABEL = "new-eis"


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True,
                          encoding="utf-8").stdout


def ceq_of(title: str) -> str | None:
    m = re.search(r"\b(\d{8})\b", title)
    return m[1] if m else None


def main() -> int:
    gh("label", "create", LABEL, "--color", "1f5f8b", "--force",
       "--description", "EIS whose PDFs still need downloading and scanning")
    issues = json.loads(gh("issue", "list", "--label", LABEL, "--state", "all",
                           "--limit", "1000", "--json", "number,title,state"))
    known = {ceq_of(i["title"]) for i in issues}

    scans = json.loads((ROOT / "data" / "scans.json").read_text(encoding="utf-8"))
    open_eis = json.loads((ROOT / "data" / "open.json").read_text(encoding="utf-8"))["eis"]
    still_open = {e["ceq"] for e in open_eis}

    opened = 0
    for e in open_eis:
        if e["ceq"] in known or e["ceq"] in scans:
            continue
        gh("issue", "create", "--title", issue_title(e), "--body", issue_body(e),
           "--label", LABEL)
        opened += 1
    closed = 0
    for i in issues:
        ceq = ceq_of(i["title"])
        if i["state"] != "OPEN" or not ceq:
            continue
        if ceq in scans:
            reason = "Scan results are published; closing."
        elif ceq not in still_open:
            reason = "This EIS is no longer open for comment; closing."
        else:
            continue
        gh("issue", "close", str(i["number"]), "--comment", reason)
        closed += 1

    print(f"issues: {opened} opened, {closed} closed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
