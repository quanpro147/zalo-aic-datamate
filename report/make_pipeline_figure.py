"""Draw figures/pipeline.pdf (needs matplotlib)."""
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

OUT = Path(__file__).resolve().parent / 'figures'
BLUE, ORANGE, GREEN, GREY = '#dbe9f6', '#fde5cc', '#d9efd9', '#eeeeee'


def box(ax: plt.Axes, x: float, y: float, w: float, h: float, text: str, color: str) -> None:
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle='round,pad=0.02,rounding_size=0.08', fc=color, ec='#444444', lw=0.8))
    ax.text(x + w / 2, y + h / 2, text, ha='center', va='center', fontsize=7)


def arrow(ax: plt.Axes, start: tuple[float, float], end: tuple[float, float], label: str = '',
          offset: tuple[float, float] = (0, 0)) -> None:
    ax.annotate('', xy=end, xytext=start, arrowprops={'arrowstyle': '-|>', 'lw': 0.8, 'color': '#444444'})
    if label:
        ax.text((start[0] + end[0]) / 2 + offset[0], (start[1] + end[1]) / 2 + offset[1], label, fontsize=6,
                ha='left', va='center', style='italic')


def main() -> None:
    fig, ax = plt.subplots(figsize=(3.45, 3.9))
    ax.set_xlim(0, 7); ax.set_ylim(0, 8); ax.axis('off')
    box(ax, 0.2, 7.0, 4.6, 0.8, 'Load tables, build audited views\n(CPU, once per business)', GREY)
    box(ax, 0.2, 5.3, 4.6, 0.95, 'Fast path\nrules and 9B parse the intent;\naudited Python metric computes it', BLUE)
    box(ax, 0.2, 3.35, 4.6, 1.1, 'Code path (9B)\n3 programs in a sandbox:\npandas, SQL, step by step', BLUE)
    box(ax, 0.2, 1.5, 4.6, 0.95, 'Verifier (4B)\nscores each executed candidate\nof an abstained question', ORANGE)
    box(ax, 0.2, 0.1, 4.6, 0.55, 'Abstain', GREY)
    box(ax, 5.75, 1.5, 1.1, 4.75, 'Answer', GREEN)
    arrow(ax, (2.5, 6.97), (2.5, 6.3))
    arrow(ax, (2.5, 5.27), (2.5, 4.5), 'intents differ or no metric', (0.12, 0))
    arrow(ax, (2.0, 3.32), (2.0, 2.5), 'too few votes or intent conflict', (0.12, 0))
    arrow(ax, (2.5, 1.47), (2.5, 0.7), 'P(Yes) < 0.95', (0.12, 0))
    for y, text in ((5.78, 'agree'), (3.9, '2 votes'), (1.98, '≥ 0.95')):
        arrow(ax, (4.85, y), (5.7, y))
        ax.text(5.27, y + 0.17, text, fontsize=6, ha='center', style='italic')
    OUT.mkdir(exist_ok=True)
    fig.savefig(OUT / 'pipeline.pdf', bbox_inches='tight', pad_inches=0.02)
    fig.savefig(OUT / 'pipeline_preview.png', dpi=200, bbox_inches='tight', pad_inches=0.02)


if __name__ == '__main__':
    main()
