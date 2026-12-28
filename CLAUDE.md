# FermentIQ rules

FermentIQ is a Streamlit app (`app.py` starts it, `fermentiq/webapp.py` holds its pages) plus a pure-Python
package (`fermentiq/`) that reviews bioreactor batch records like a QA reviewer and works out growth kinetics.

## Data and safety
- Python computes; models never do. Every number in a finding or report comes from Python code
  (checks.py, kinetics.py). An AI model may only extract text into the BatchRecord schema or
  explain findings that Python already produced.
- Never guess a reading. An entry that isn't clearly one value is flagged (`checks.check_readings`) and left
  out of every result.
- Privacy promise: uploads are analyzed in memory for the visitor's session only. Nothing from an
  uploaded file is written to disk, logged, cached across sessions, or sent anywhere unless a
  signed-in user opts in. Never weaken this without Hommi's explicit OK.
- Every uploaded file goes through `fermentiq.safe_parse.parse_upload` (real-PDF check, page limit,
  parse in a separate process with a time limit). Never call `parse_record` on an upload directly.
- Never log file contents, parsed values, file names or findings. Errors shown to visitors stay generic
  (showErrorDetails = "none").
- Escape every value that comes from a PDF before it goes into HTML (html.escape). The full report is
  shown with st.iframe, which runs JavaScript with same-origin access, so unescaped text is an XSS hole.
  Its policy tag (`html_report.POLICY`) is the second lock: no script but Streamlit's own runs. Never loosen it.
  In the app, PDF text going into st.markdown/caption/error goes through `report.md_escape`, and into
  st.html through `webview.e`. The charts on the page (live_charts.py) hold only numbers, never PDF text.
  The page runs one script of its own, the constant `webview.BACK_BUTTON`: never turn on
  `unsafe_allow_javascript` for anything else.
  Excel exports never store a cell as a formula, and file names come only from `report.run_id`.
  `tests/test_hostile_input.py` plants attacks in every field: extend it when adding a new output.
- Real lab data lives only in data/private/ and tests/private/, which are git-ignored. Never commit them.
  Public tests use samples/sample_batch_record.pdf only.
- Secrets (API keys, database URLs) go in .streamlit/secrets.toml locally and Streamlit Cloud secrets
  in production. Never in code or git.

## How to work
- Python 3.12 or newer (numpy and scipy pins need it): `python3.12 -m venv .venv`,
  `pip install -r requirements-dev.txt`.
- Run `python -m pytest` before every commit. Add a test for every new rule or finding.
- For any UI change, run `streamlit run app.py`, click "Try the sample record" and check it in a browser.
- One feature per branch and per pull request. Never push to `main` directly.
- Show a plan before any multi-file change, and explain changes in plain words.
- Ask before installing a new package, adding a service or account, or sending data to an outside API.
