# EISs open for public comment

A small dashboard that helps scientists find federal Environmental Impact
Statements (EISs) they can comment on now, by state and by scientific field.

- **Daily:** a GitHub Actions job reads EPA's
  [e-NEPA database](https://cdxapps.epa.gov/cdx-enepa-II/public/action/eis/search?search=&commonSearch=openComment)
  for EISs open for comment, including each one's comment deadline, contact and
  document list, and commits `data/open.json`. GitHub Pages serves the site.
- **For each new EIS** the job opens a GitHub issue (label `new-eis`) with the
  link and a checklist of its PDFs, so you are notified by email.
- **Field tags** come from a keyword scan of the PDFs, which you run locally.
  EPA puts the PDF downloads behind a "not a robot" check, so they are
  downloaded by hand; everything after that is automatic.

```
index.html, assets/      the dashboard (static; d3 + us-atlas from jsDelivr)
data/open.json           EISs open for comment          (written by the job)
data/seen.json           CEQ number -> date first seen  (written by the job)
data/scans.json          keyword scan results           (written by scan.py)
fields.toml              scientific fields and their keywords
scripts/fetch.py         daily fetch (standard library only)
scripts/sync_issues.py   opens/closes the to-do issues
scripts/scan.py          PDF keyword scan (needs pypdf; run with uv)
inbox/                   your downloaded PDFs (git-ignored, never published)
```

## Setup (once)

1. Create an empty repository on GitHub and push this folder to it.
2. **Settings → Pages:** Source "Deploy from a branch", branch `main`, folder `/ (root)`.
3. **Settings → Actions → General → Workflow permissions:** "Read and write permissions".
4. **Actions tab → Daily EIS update → Run workflow** to run it once now.
   The first run opens one issue for every EIS currently open for comment.
5. To get the issue emails: **Watch → All Activity** on the repository, and
   check that email is on under GitHub **Settings → Notifications**.

## Weekly routine

1. An issue arrives for a new EIS. Open the EPA link, tick the check box,
   and download the PDFs.
2. Save them to `inbox/<CEQ number>/`, e.g. `inbox/20260151/`.
3. Run the scan and publish the results:

   ```
   uv run scripts/scan.py
   git add data/scans.json
   git commit -m "Scan 20260151"
   git push
   ```

   The push closes the issue and the field tags appear on the site within a
   few minutes.

To change the fields, edit `fields.toml` and rescan everything with
`uv run scripts/scan.py --all`. Pages that are scanned images have no text and
are reported in the output; they would need OCR.

## Running locally

```
python scripts/fetch.py
python -m http.server 8765
```

Then open http://127.0.0.1:8765.

## Notes

- The database records when an EIS is published, not when a project is
  approved; the approval is a separate Record of Decision.
- The fetch waits 2 seconds between detail pages (about 15 per day), so the
  load on EPA's server is very small.
- GitHub pauses scheduled workflows in repositories with no activity for 60
  days. The job's own daily commits normally keep it active; if it is ever
  paused, re-enable it on the Actions tab.
