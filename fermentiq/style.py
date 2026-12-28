"""Report themes: one set of colors drives the charts, the web report and the PDF.

Every chart and report takes a Theme. Series colors were checked for colorblind
safety against each theme's own background (Print is greyscale and relies on
marker shapes and line styles instead of color).
"""

from dataclasses import dataclass, field
from pathlib import Path

FONTS = Path(__file__).parent / "fonts"  # Fira Sans (open licence, OFL.txt) for the PDF and the charts


@dataclass(frozen=True)
class Theme:
    key: str
    label: str
    description: str
    dark: bool
    surface: str          # background of the report and its charts
    ink: str              # titles, values
    ink_secondary: str    # smaller text, legends, axis labels
    muted: str            # lines that aren't data: the fitted curve, boxes to tick, lines to sign on
    grid: str
    baseline: str
    pen: str              # the reviewer's pen: right values and links
    series: tuple         # data colors, always used in this order
    status: dict = field(default_factory=dict)  # critical / major / minor (always shown with a text label)
    markers: tuple = ("o", "o", "o")
    linestyles: tuple = ("-", "-", "-")
    paper: str = "#efeee8"  # behind words and numbers quoted from the record
    paper_ink: str = "#1b2430"

    @property
    def line(self):
        """Lines between the parts of a report. The grid of a chart is too faint for them in a dark look."""
        return self.baseline if self.dark else self.grid

    @property
    def paper_pen(self):
        """What strikes through a wrong number. Paper is light in every look, so a light pen would not show on it."""
        return "#2456d6" if self.dark else self.pen


ON_DARK = {"critical": "#d03b3b", "major": "#ec835a", "minor": "#fab219"}
ON_WHITE = {"critical": "#d03b3b", "major": "#e0652f", "minor": "#c98500"}  # the same colors, dark enough to be seen

THEMES = {
    "classic": Theme(
        "classic", "Classic", "White with blue and orange. Balanced for screen and print.", False,
        surface="#ffffff", ink="#0b0b0b", ink_secondary="#52514e", muted="#898781",
        grid="#e1e0d9", baseline="#c3c2b7", pen="#2456d6",
        series=("#2a78d6", "#eb6834", "#1baf7a"), status=ON_WHITE),
    "dark": Theme(
        "dark", "Dark", "Dark background for screens and presentations. Not for printing.", True,
        surface="#1a1a19", ink="#ffffff", ink_secondary="#c3c2b7", muted="#898781",
        grid="#2c2c2a", baseline="#383835", pen="#8fb0ff",
        series=("#3987e5", "#d95926", "#199e70"), status=ON_DARK, paper="#f4f3ef"),
    "print": Theme(
        "print", "Print (black & white)", "Pure white and greyscale. Lines and markers stay distinct on a "
        "black-and-white printer or photocopy.", False,
        surface="#ffffff", ink="#000000", ink_secondary="#333333", muted="#666666",
        grid="#dddddd", baseline="#999999", pen="#000000",
        series=("#000000", "#555555", "#888888"),
        status={"critical": "#000000", "major": "#666666", "minor": "#8c8c8c"},
        markers=("o", "s", "^"), linestyles=("-", "--", ":"), paper="#eeeeee", paper_ink="#000000"),
    "lab": Theme(
        "lab", "Lab / clinical", "Crisp white with navy and teal. A formal QA-document look.", False,
        surface="#ffffff", ink="#0f1e2e", ink_secondary="#3d4f63", muted="#7a8796",
        grid="#e3e8ee", baseline="#c2ccd6", pen="#2d5fa8",
        series=("#2d5fa8", "#e07a2e", "#009aa0"), status=ON_WHITE, paper="#eceff2"),
    "modern": Theme(
        "modern", "Modern tech", "Charcoal-blue with mint and electric-blue accents. The look of the website.", True,
        surface="#111827", ink="#e6edf5", ink_secondary="#a9b6c6", muted="#6b7a8f",
        grid="#1f2a3a", baseline="#2c3a4f", pen="#3ee6b0",
        series=("#10a882", "#3b8ef0", "#d6578f"), status=ON_DARK, paper="#f4f3ef"),
}
DEFAULT_THEME = "classic"

CHART_SIZE = 7.5, 3.6  # inches; every chart uses the same size
CHART_SIZE_IN_REPORT = 3.75, 2.4  # two stand side by side


def get_theme(theme):
    """Accept a Theme or a theme key ('classic', 'dark', ...)."""
    if isinstance(theme, Theme):
        return theme
    return THEMES[theme or DEFAULT_THEME]


def rc_params(theme, in_report=False):
    """Matplotlib settings for a theme (applied per chart, never globally)."""
    t = get_theme(theme)
    return {
        "figure.figsize": CHART_SIZE_IN_REPORT if in_report else CHART_SIZE,
        "figure.constrained_layout.use": True,  # everything beside, above and below the axes gets the room it needs
        "font.family": ["Fira Sans", "DejaVu Sans"],
        "font.size": 9.5,
        "figure.facecolor": t.surface,
        "savefig.facecolor": t.surface,
        "figure.dpi": 240 if in_report else 150,
        "axes.facecolor": t.surface,
        "axes.edgecolor": t.baseline,
        "axes.linewidth": 1,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "axes.grid.axis": "y",
        "axes.axisbelow": True,
        "axes.labelcolor": t.ink_secondary,
        "axes.labelsize": 9,
        "axes.titlesize": 11,
        "axes.titleweight": "bold",
        "axes.titlecolor": t.ink,
        "axes.titlelocation": "left",
        "axes.titlepad": 22,
        "grid.color": t.grid,
        "grid.linewidth": 0.8,
        "grid.linestyle": "-",
        "xtick.color": t.ink_secondary,
        "ytick.color": t.ink_secondary,
        "xtick.labelsize": 8.5,
        "ytick.labelsize": 8.5,
        "xtick.major.size": 0,
        "ytick.major.size": 0,
        "lines.linewidth": 2,
        "lines.markersize": 7,
        "lines.markeredgewidth": 1.5,
        "lines.markeredgecolor": t.surface,  # thin surface ring keeps overlapping markers legible
        "lines.solid_capstyle": "round",
        "lines.solid_joinstyle": "round",
        "legend.frameon": False,
        "legend.fontsize": 8.5,
        "legend.labelcolor": t.ink_secondary,
        "text.color": t.ink_secondary,
    }
