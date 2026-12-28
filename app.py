"""FermentIQ web app: upload a batch record, review it, download the report.

Run locally:  streamlit run app.py   (or double-click "Start FermentIQ App.bat")

This file only loads the current code and hands over to fermentiq/webapp.py, where the pages are.
"""

if __name__ == "__main__":  # the process that reads a PDF imports this file too; it must not run the app again
    import sys
    import threading
    from pathlib import Path

    import streamlit as st

    st.set_page_config(page_title="FermentIQ", page_icon=":material/science:", layout="wide")

    @st.cache_resource(show_spinner=False)
    def import_lock():
        """One lock for the whole server: visitors who arrive together load the code one after another."""
        return threading.Lock()

    # After a deploy, Streamlit Cloud runs the new app.py but can keep the previous fermentiq modules in memory
    # (seen live: an ImportError for a function added in the same deploy). If any package file changed since the
    # modules were loaded, drop them so this run imports the code that is deployed.
    files = sorted((Path(__file__).parent / "fermentiq").glob("*.py"))
    stamp = tuple((f.name, f.stat().st_mtime_ns, f.stat().st_size) for f in files)
    with import_lock():
        loaded = sys.modules.get("fermentiq")
        if loaded is not None and getattr(loaded, "code_stamp", None) != stamp:
            for name in [n for n in sys.modules if n.split(".")[0] == "fermentiq"]:
                del sys.modules[name]
        import fermentiq
        from fermentiq import webapp
        fermentiq.code_stamp = stamp
    webapp.main(stamp)
