"""The report as a PDF, in the look of the website, built in memory.

First what to correct, the worst first, then the questions to settle, what the run shows, and lines to sign on.
Every text is broken into lines before anything is drawn, so that a problem and its fix stay together on a page.
"""

import io
import logging
import re
from pathlib import Path
from typing import NamedTuple

import matplotlib
from fpdf import FPDF, ViewerPreferences

from . import about
from .charts import chart_panels, render_png
from .checks import is_correction
from .guidance import ISSUE_NAMES, how_to_fix
from .report import (KEY_FIGURES, QUOTED, SAMPLE_BASIS, SAMPLE_COLUMNS, SEVERITY_LABELS, SEVERITY_MEANINGS, SIGN_HERE,
                     checked_on, headline, interpretation, key_figures, pages, questions_for_review, sample_rows,
                     sample_short, verdict)
from .style import CHART_SIZE_IN_REPORT, FONTS, get_theme

# fpdf2 warns about characters its font lacks by quoting them, which would put record text in the server log
logging.getLogger("fpdf").setLevel(logging.ERROR)
OTHER_FONTS = Path(matplotlib.get_data_path()) / "fonts" / "ttf"

# in mm, on an A4 page of 210 x 297
MARGIN, WIDTH = 16, 178
TOP, BOTTOM = 20, 279  # where the text of a page starts and ends
COLUMN, GAP = 85, 8  # two charts side by side
ENTRIES, ADVICE = 100, 72  # a problem's entries, and beside them the reason and the fix
POINT = 25.4 / 72
PAPER = 0.9  # what a quote's paper shows left and right of the text
LONGEST = 300  # characters: a longer text from a record is cut, so that every entry fits on a page
UNKNOWN = "□"  # shown for a character that none of the fonts has


class Look(NamedTuple):
    """How a piece of text looks."""
    size: float = 9
    font: str = "Regular"  # Regular, Medium and Bold are Fira Sans. Typed is for quotes from the record, on paper
    color: str = "ink"  # one of the theme's colors
    slanted: bool = False
    struck: bool = False
    link: str = ""


SMALL = Look(8.5, color="ink_secondary")
QUOTE = Look(font="Typed", color="paper_ink")


class Block(NamedTuple):
    """A text broken into lines, so its height is known before it is drawn."""
    lines: list  # of [(x, text, look), ...]
    leading: float  # from one line to the next

    @property
    def height(self):
        return len(self.lines) * self.leading


def rgb(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def short(value):
    """One paragraph of limited length. A no-break space stays one."""
    text = re.sub(r"[^\S\u00a0]+", " ", str(value)).strip()
    return text if len(text) <= LONGEST else text[:LONGEST - 1] + "…"


class Report(FPDF):
    """The page frame and the few things that are drawn on it."""

    def __init__(self, theme, title):
        super().__init__(format="A4")
        self.t, self.running_title = theme, title
        for name in ("Regular", "Medium", "Bold"):
            self.add_font(name, "", FONTS / f"FiraSans-{name}.ttf")
        self.add_font("Typed", "", OTHER_FONTS / "STIXGeneral.ttf")
        self.add_font("Spare", "", OTHER_FONTS / "DejaVuSans.ttf")
        self.set_fallback_fonts(["Spare"])  # for characters the others lack
        self.characters = {code for font in self.fonts.values() for code in font.cmap}
        self.alias_nb_pages(None)  # or "{nb}" in a record would turn into the number of pages
        self.set_auto_page_break(False)  # see room()
        self.c_margin = 0
        self.at = TOP  # how far down the page is filled
        self.set_title(f"Batch record review: {title}")
        self.set_author(about.NAME)
        self.set_lang("en")
        self.viewer_preferences = ViewerPreferences(display_doc_title=True)

    # ---------- the page ----------

    def header(self):
        if self.t.dark:
            self.set_fill_color(*rgb(self.t.surface))
            self.rect(0, 0, self.w, self.h, "F")
        self.put(self.flow(40, (about.NAME, Look(9.5, "Bold"))), MARGIN, 9)
        title = "Batch record review" if self.page_no() == 1 else self.running_title
        self.right(self.flow(130, (title, SMALL)).lines[0][0][1].rstrip(), 9)
        self.at = TOP

    def number_pages(self):
        """The last line of every page, written at the end: only then is it known how many there are."""
        for page in self.pages:
            self.page = page
            self.put(self.flow(130, (f"{about.NAME} by {about.AUTHOR}, ", SMALL), web_address(about.GITHUB_URL)),
                     MARGIN, 284)
            self.right(f"Page {page} of {len(self.pages)}", 284)

    def right(self, text, y):
        """One small line that ends at the right margin."""
        self.use(SMALL)
        self.set_xy(MARGIN + WIDTH - self.get_string_width(text), y)
        self.cell(None, SMALL.size * 1.42 * POINT, text)

    def room(self, height):
        """Start a new page unless this one has room for something this high. True: it has."""
        fits = self.at + height <= BOTTOM
        if not fits:
            self.add_page()
        return fits

    # ---------- text ----------

    def use(self, look):
        # the typed font looks smaller than Fira Sans in the same size
        self.set_font(look.font, size=look.size * (1.08 if look.font == "Typed" else 1))
        self.current_font_is_set_on_page = False  # fpdf2 loses track of it after a text that ends in the spare font
        self.set_text_color(*rgb(getattr(self.t, look.color)))

    def flow(self, width, *runs):
        """Break runs of (text, look) into lines no wider than width."""
        lines, x = [[]], 0
        for text, look in runs:
            text = "".join(char if ord(char) in self.characters else UNKNOWN for char in text)
            self.use(look)
            paper = PAPER if look.font == "Typed" else 0
            words = []
            for word in re.findall("[^ ]+ *| +", text):  # each with the spaces after it; one that is too wide is cut
                words += word if self.get_string_width(word.rstrip()) > width - 2 * paper else [word]
            x += paper
            start = None  # of this run on the current line
            for word in words:
                if x + self.get_string_width(word.rstrip()) + paper > width and lines[-1]:
                    lines.append([])
                    x, start = paper, None
                if start is None:
                    start = x
                    lines[-1].append((start, word, look))
                else:
                    lines[-1][-1] = (start, lines[-1][-1][1] + word, look)
                x += self.get_string_width(word)
            x += paper
        size = max(look.size for _, look in runs)
        return Block(lines, size * (1.42 if size < 12 else 1.24) * POINT)

    def put(self, block, x, y):
        """Draw a block. Returns where it ends."""
        for i, line in enumerate(block.lines):
            top = y + i * block.leading
            for left, text, look in line:
                left, text = left + x, text.rstrip()
                if not text:
                    continue
                self.use(look)
                width = self.get_string_width(text)
                if look.font == "Typed":
                    self.set_fill_color(*rgb(self.t.paper))
                    self.rect(left - PAPER, top + 0.1, width + 2 * PAPER, block.leading - 0.2, "F")
                self.set_xy(left, top)
                if look.slanted:  # there is no italic Fira Sans among the fonts
                    with self.skew(ax=11, x=left, y=top + block.leading * 0.72):
                        self.cell(None, block.leading, text)
                else:
                    self.cell(None, block.leading, text, link=look.link)
                if look.struck:
                    self.stroke(self.t.paper_pen, 0.35)
                    self.line(left - 0.5, top + block.leading * 0.55, left + width + 0.5, top + block.leading * 0.51)
        return y + block.height

    def text_at(self, x, y, width, *runs):
        """A text in a column. Returns where it ends."""
        return self.put(self.flow(width, *runs), x, y)

    # ---------- lines and marks ----------

    def stroke(self, color, width):
        self.set_draw_color(*rgb(color))
        self.set_line_width(width)

    def rule(self, y, x=MARGIN, width=WIDTH, color=None):
        self.stroke(color or self.t.line, 0.2)
        self.line(x, y, x + width, y)

    def mark(self, severity, x, y, size):
        """Severity has a shape as well as a color: critical diamond, major disc, minor ring."""
        color = self.t.status[severity] if severity else self.t.pen
        self.set_fill_color(*rgb(color))
        if severity == "critical":
            middle, reach = size / 2, size * 0.58
            self.polygon([(x + middle + dx * reach, y + middle + dy * reach)
                          for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0))], style="F")
        elif severity == "minor":
            line = size * 0.2
            self.stroke(color, line)
            self.ellipse(x + line / 2, y + line / 2, size - line, size - line)
        else:
            self.ellipse(x, y, size, size, "F")


def web_address(url):
    """A link that can also be read on paper."""
    return about.address(url), SMALL._replace(color="pen", link=url)


# ---------- parts of the report ----------

def section(pdf, title, note="", severity=None, needs=0):
    """A heading over a line. needs: the height of what has to stand on the same page."""
    if pdf.room(17 + needs):
        pdf.at += 6
    y = pdf.y = pdf.at
    pdf.start_section(title)  # in the bookmarks of the PDF
    x = MARGIN
    if severity:
        pdf.mark(severity, x + 0.4, y + 1.5, 3)
        x += 5.5
    pdf.text_at(x, y, WIDTH - 6, (title, Look(13, "Medium")), (f"   {note}", SMALL._replace(size=9)))
    pdf.rule(y + 7.6)
    pdf.at = y + 10.2


def top(pdf, record, findings, kin):
    """The title, what the record is, the verdict and the key figures."""
    title, species, run = headline(record, kin)
    grey = Look(9.5, color="ink_secondary")
    y = pdf.text_at(MARGIN, pdf.at + 1, WIDTH, (short(title), Look(23, "Bold")))
    y = pdf.text_at(MARGIN, y + 1, WIDTH, (species, grey._replace(slanted=True)),
                    (" " * run.startswith(" ") + short(run), grey))
    y = pdf.text_at(MARGIN, y, WIDTH, (f"File: {short(Path(record.source).name)}. Checked on {checked_on()}.", grey))
    pdf.rule(y + 4.5)
    y += 9
    _, label, severity, reason = verdict(findings)
    pdf.mark(severity, MARGIN + 0.6, y + 1.7, 4)
    left = pdf.text_at(MARGIN + 7.5, y, 70, (label, Look(17, "Bold")))
    ends = [pdf.text_at(MARGIN, left + 0.8, 76, (reason, SMALL._replace(size=9)))]
    step = (WIDTH - 86) / len(KEY_FIGURES)
    for i, (name, (value, note)) in enumerate(zip(KEY_FIGURES, key_figures(kin))):
        x = MARGIN + 86 + i * step
        below = pdf.text_at(x, y + 0.6, step - 2, (name, SMALL))
        below = pdf.text_at(x, below, step - 2, (value, Look(17, "Medium")))
        ends.append(pdf.text_at(x, below, step - 2, (note, SMALL)))
    pdf.at = max(ends)


class Issue:
    """One problem: every entry it is in, with a box to tick, and beside them the reason and the fix, each said once."""

    def __init__(self, pdf, rows):
        check = rows["check"].iloc[0]
        one_reason = rows["message"].nunique() == 1
        self.pdf, self.name = pdf, ISSUE_NAMES.get(check, check)
        self.advice = [pdf.flow(ADVICE, (short(rows["message"].iloc[0]), SMALL))] if one_reason else []
        self.advice.append(pdf.flow(ADVICE, ("How to fix ", Look(8.5, "Medium", "pen")),
                                    (how_to_fix(check), Look(8.5))))
        self.entries = [self.entry(row, reason=not one_reason) for _, row in rows.iterrows()]
        together = 6 + sum(self.height(entry) for entry in self.entries[:3])  # further entries may go to the next page
        self.needs = max(together, sum(block.height for block in self.advice) + 1)

    def entry(self, row, reason):
        """(where across the page, text) for each part of an entry."""
        recorded, expected, corrected = short(row["recorded"]), short(row["expected"]), is_correction(row)
        quoted = row["check"] in QUOTED and recorded != "blank"
        if corrected:  # a number stays beside its unit
            recorded, expected = recorded.replace(" ", "\u00a0"), expected.replace(" ", "\u00a0")
            right = [("  ", Look()), (expected, Look(font="Medium", color="pen"))]
        else:
            right = [("  should be ", Look(color="ink_secondary")), (expected, Look())]
        values = [self.pdf.flow(ENTRIES - 41, (recorded, QUOTE._replace(struck=corrected) if quoted else Look()), *right)]
        if reason:
            values.append(self.pdf.flow(ENTRIES - 41, (short(row["message"]), SMALL)))
        return [(5, [self.pdf.flow(15.5, (sample_short(row["sample"]), Look(font="Medium")))]),
                (21, [self.pdf.flow(18, (pages(row["page"]), Look(color="ink_secondary")))]), (41, values)]

    @staticmethod
    def height(entry):
        return max(sum(block.height for block in blocks) for _, blocks in entry) + 1.2

    def draw(self):
        pdf, first_page, below = self.pdf, self.pdf.page_no(), self.pdf.at
        pdf.at = pdf.text_at(MARGIN, pdf.at, ENTRIES, (self.name, Look(10, "Medium"))) + 0.6
        for block in self.advice:
            below = pdf.put(block, MARGIN + WIDTH - ADVICE, below) + 0.6
        for entry in self.entries:
            if not pdf.room(self.height(entry)):
                pdf.at = pdf.text_at(MARGIN, pdf.at, ENTRIES, (f"{self.name}, continued", Look(10, "Medium"))) + 0.6
            pdf.stroke(pdf.t.muted, 0.25)
            pdf.rect(MARGIN + 0.2, pdf.at + 0.9, 2.7, 2.7)
            for x, blocks in entry:
                y = pdf.at
                for block in blocks:
                    y = pdf.put(block, MARGIN + x, y)
            pdf.at += self.height(entry)
        if pdf.page_no() == first_page:
            pdf.at = max(pdf.at, below)


def corrections(pdf, findings):
    """What to correct, the worst first."""
    for key, name in SEVERITY_LABELS.items():
        rows = findings[findings["severity"] == key]
        if rows.empty:
            continue
        issues = [Issue(pdf, group) for _, group in rows.groupby("check", sort=False)]
        count = f"{len(rows)} finding{'s' * (len(rows) != 1)}: {SEVERITY_MEANINGS[key]}"
        section(pdf, name, count, key, needs=issues[0].needs)
        for issue in issues:
            if issue is not issues[0] and pdf.room(issue.needs + 4):
                pdf.rule(pdf.at + 1)
                pdf.at += 3.6
            issue.draw()


def listed(pdf, title, lines):
    """A section of '- item' or '1. item' lines, or of one plain sentence, on one page if it fits on one."""
    marks, texts = zip(*(re.match(r"(-|\d+\.|)\s?(.*)", line).groups() for line in lines.splitlines()))
    blocks = [pdf.flow(WIDTH - 6, (text, Look(9.5))) for text in texts]
    section(pdf, title, needs=sum(block.height + 1 for block in blocks))
    for mark, block in zip(marks, blocks):
        for line in block.lines:
            pdf.room(block.leading)
            if line is block.lines[0]:
                pdf.text_at(MARGIN, pdf.at, 6, (mark.replace("-", "•"), Look(9.5, color="ink_secondary")))
            pdf.at = pdf.put(Block([line], block.leading), MARGIN + 6 * bool(mark), pdf.at)
        pdf.at += 1


def charts(pdf, kin):
    """Side by side, each under its title and what it says. Without numbers for a chart, the reason."""
    panels = chart_panels(kin)
    for pair in (panels[:2], panels[2:]):
        texts = [pdf.flow(COLUMN, (note, SMALL)) for _, note, _, _ in pair]
        high = COLUMN * CHART_SIZE_IN_REPORT[1] / CHART_SIZE_IN_REPORT[0] if any(plot for *_, plot in pair) else 0
        above = 6.5 + max(text.height for text in texts)
        pdf.room(above + high)
        for i, ((title, _, description, plot), text) in enumerate(zip(pair, texts)):
            x = MARGIN + i * (COLUMN + GAP)
            pdf.put(text, x, pdf.text_at(x, pdf.at, COLUMN, (title, Look(10.5, "Medium"))))
            if plot:
                pdf.image(io.BytesIO(render_png(plot, kin, pdf.t, in_report=True)), x, pdf.at + above, COLUMN,
                          alt_text=description)
        pdf.at += above + high + 5


def sample_table(pdf, df):
    """On one page if it fits on one. A longer one goes on under the same headings."""
    widths = 16, 20, 18, 19, 19, 29, 57
    look = {"th": SMALL, "td": Look(8.5)}
    rows = [("th", [name for name, _ in SAMPLE_COLUMNS])] + [("td", cells) for cells in sample_rows(df)]
    lines = [[pdf.flow(width - 4, (short(cell), look[tag])) for cell, width in zip(cells, widths)] for tag, cells in rows]
    heights = [max(block.height for block in line) + 1.4 for line in lines]
    section(pdf, "Sample data", needs=sum(heights) + 6)
    pdf.at = pdf.text_at(MARGIN, pdf.at, WIDTH, (SAMPLE_BASIS, SMALL)) + 1.5

    def draw(line, height):
        x = MARGIN
        for block, width, (_, right) in zip(line, widths, SAMPLE_COLUMNS):
            if right:
                pdf.use(look["td"])
                block_width = max(pdf.get_string_width(text) for row in block.lines for _, text, _ in row)
                pdf.put(block, x + width - 6 - block_width, pdf.at)
            else:
                pdf.put(block, x, pdf.at)
            x += width
        pdf.at += height
        pdf.rule(pdf.at - 0.7)

    draw(lines[0], heights[0])
    for line, height in zip(lines[1:], heights[1:]):
        if not pdf.room(height):
            draw(lines[0], heights[0])
        draw(line, height)


def sign_off(pdf, look_name):
    """Lines to sign on paper, and who made the report."""
    pdf.room(29)
    pdf.at += 12
    for i, text in enumerate(SIGN_HERE):
        x = MARGIN + i * (COLUMN + GAP)
        pdf.rule(pdf.at, x, COLUMN, pdf.t.muted)
        pdf.text_at(x, pdf.at + 1, COLUMN, (text, SMALL))
    pdf.text_at(MARGIN, pdf.at + 8, WIDTH, (f"{about.NAME} is a biomanufacturing project by {about.AUTHOR}: ", SMALL),
                web_address(about.GITHUB_URL), (" and ", SMALL), web_address(about.LINKEDIN_URL),
                (f". Look of this report: {look_name}.", SMALL))


def build_pdf(record, findings, kin, theme=None):
    """The report as PDF bytes, in the chosen look."""
    t = get_theme(theme)
    pdf = Report(t, short(headline(record, kin)[0]))
    pdf.add_page()
    top(pdf, record, findings, kin)
    corrections(pdf, findings)
    listed(pdf, "Questions to settle with the team", questions_for_review(findings, kin["table"]))
    listed(pdf, "What the run shows", interpretation(findings, kin))
    pdf.at += 3
    charts(pdf, kin)
    sample_table(pdf, kin["table"])
    sign_off(pdf, t.label)
    pdf.number_pages()
    return bytes(pdf.output())
