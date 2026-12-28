# FermentIQ

[![Open in Streamlit](https://static.streamlit.io/badges/streamlit_badge_black_white.svg)](https://fermentiq-batch-review.streamlit.app)

**Automated batch record review and growth analysis for bioreactor runs.**

**Live app: [fermentiq-batch-review.streamlit.app](https://fermentiq-batch-review.streamlit.app)**. Upload a batch
record, or [open the review of the sample record](https://fermentiq-batch-review.streamlit.app/?view=sample).
If nobody has used the app for a while, its free host puts it to sleep: click the button to wake it, which takes
about half a minute.

[![The front page: a batch record with a wrong pellet weight struck through and the right one written beside it](docs/front-page.png)](https://fermentiq-batch-review.streamlit.app)

Upload a BioFlo 120 batch record (PDF) and FermentIQ re-checks every calculation and entry the way a QA
reviewer would, flags documentation gaps, works out the growth kinetics, and gives you a report in the look
and format you choose.

Built by **Mohammad Hommam Ijaz** · [GitHub](https://github.com/mhommii) ·
[LinkedIn](https://www.linkedin.com/in/mohammad-hommam-ijaz/)

## The problem
Bioreactor runs are documented on paper-style batch records. Reviewing them by hand is slow, and errors slip
through: wrong calculations, inconsistent times, missing signatures, readings outside an instrument's range.
Turning the same record into growth kinetics usually means retyping it into a spreadsheet.

## What it does
**Batch record checker** (data integrity and Good Documentation Practice)
- Reports every reading that is missing or can't be read as one clear value. It never guesses one
- Recalculates pellet weights and dilution-corrected absorbance
- Cross-checks time points against clock times and between pages
- Flags OD readings near the spectrophotometer limit, pH probe vs meter disagreement, and process deviations
- Checks Gram stain results against the organism's Gram type
- Finds GDP gaps: missing or unknown initials, self-verification, blank fields, unused rows not struck
  through, inconsistent dates, units and terminology

**Growth kinetics**
- μmax from the steepest straight stretch of ln(OD600), plus doubling time
- Logistic growth fit (maximum OD), growth phase for each interval, alongside pH
- Only results the readings can carry: a sample without a clear time or OD600 is left out by name, and a culture
  that didn't grow gets a dash and the reason instead of a number

**The review page**
- An overall verdict and the key numbers, then every finding with its page, the right value and how to fix it,
  grouped by severity, page or sample
- The record itself, marked in blue pen like a reviewer's copy: wrong numbers struck through with the right ones beside
  them, other errors circled or underlined, and a note for each. It also shows how every entry was read
- Questions to settle with the team, charts that show a sample's values when you point at it, and the report
- Several records at once: a list shows the result of each, so you know which one to open first

![The review of the sample record: the verdict, the growth rate, and a page of the record with a wrong pellet weight struck through, other errors circled or underlined, and a numbered note for each](docs/review-page.png)

**Reports**
- A report as a PDF or a web page: the result and what to correct first on top, each problem and its fix said once,
  every entry with its page and a box to tick, then the questions, the charts, the data, and lines to sign
- An Excel workbook: the findings as a list to work through, with columns for who corrected them and when, and all the
  data, ready to filter and print
- The charts as images
- Five looks: Classic, Dark, Print (black & white), Lab / clinical, Modern tech. Each changes the text and the charts,
  and all chart colors are checked for colorblind safety

![Two pages of the PDF report: the findings with a box to tick for each entry, and the questions and charts](docs/report.png)

**Adjustable settings:** organism, Gram type, pellet culture volume, temperature setpoint and tolerance,
OD dilution limits and pH tolerance.

## Run it locally
```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
streamlit run app.py            # or double-click "Start FermentIQ App.bat"
```
In the browser, click **Try the sample record** or upload your own batch record.

**Command line** (one folder per record, with the web page, the PDF, the Excel workbook and the chart images):
```bash
python -m fermentiq                          # every PDF in data/private/raw/
python -m fermentiq "record.pdf" --theme lab
```

## Privacy
- Uploads are analyzed in memory for your session only. Nothing from the file is saved, logged or shown to
  anyone else. Each upload must be a real PDF of at most 30 pages, and it is read in a separate process
  that is stopped after 20 seconds, so one bad file can't freeze the app.
- The sample record in `samples/` is a real run with every identity removed: no institution logo or name,
  no metadata, initials replaced with neutral codes, group name and free-text notes removed. Measurements
  are unchanged. It was made with `scripts/make_public_sample.py`, which refuses to save the sample if
  anything identifying is left.
- Lab data, reports and data-specific tests live in `data/private/` and `tests/private/` and are never
  committed.

## Project layout
```
app.py                         starts the web app and loads the current code
fermentiq/webapp.py            the app's pages (landing page with upload box, review, settings, downloads)
fermentiq/webview.py           the app's own HTML pieces and their styles
fermentiq/markup.py            the record with its findings marked on it, page by page
fermentiq/live_charts.py       the four charts on the review page, drawn by the browser
fermentiq/hero.py              the landing page's 3D picture, drawn from the sample's real results
fermentiq/safe_parse.py        reads an uploaded PDF in a process of its own, with a time limit
fermentiq/parse_record.py      PDF -> structured tables (keeps raw text for GDP checks)
fermentiq/checks.py            data-integrity and GDP checks -> findings
fermentiq/guidance.py          the name of each finding and how to fix it
fermentiq/kinetics.py          μmax, doubling time, logistic fit, phases
fermentiq/settings.py          adjustable analysis settings
fermentiq/report.py            the words the page and all reports share: verdict, key figures, questions, observations
fermentiq/style.py             the five looks of a report
fermentiq/charts.py            the same four charts as images for the reports, drawn in any look
fermentiq/pdf_report.py        the report as a PDF
fermentiq/html_report.py       the report as one web page that needs nothing else
fermentiq/exports.py           the Excel workbook and the chart images
fermentiq/fonts/               Fira Sans for the PDF and the charts (open licence)
static/                        the only public folder: the fonts, the FermentIQ name and a copy of the sample
scripts/make_public_sample.py  anonymized sample from a private record (dev only)
tests/                         public tests on the anonymized sample
```

## Development
```bash
pip install -r requirements-dev.txt
python -m pytest
```
Learning walkthrough: `notebooks/01_walkthrough.ipynb`

## License
Copyright (c) 2026 Mohammad Hommam Ijaz. All rights reserved. See [LICENSE](LICENSE).
