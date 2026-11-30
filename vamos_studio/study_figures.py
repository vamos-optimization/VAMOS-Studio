"""The charts of the analysis of a comparative study.

Adapted from Evolver-Studio (evolver_studio/validation_figures.py), by the same authors: boxplots
of an indicator, a heatmap of the A12 effect sizes against the pivot, the computing time of each
contender, and Demšar's critical difference plot, black on white with a fixed size and font so
that it goes into a paper as it is. The fronts of a study are drawn with the studio's own charts
(vamos_studio/charts.py).

Nothing here depends on Streamlit.
"""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from vamos_studio.backend.indicators import indicator as indicator_entry
from vamos_studio.study_stats import FIRST_BETTER, FIRST_WORSE, NO_DIFFERENCE, magnitude

# The critical difference plot: a fixed size and font, as it goes into a paper.
CD_WIDTH = 900
CD_ROW_PIXELS = 46
CD_FONT_SIZE = 14
CD_FONT_FAMILY = "Helvetica, Arial, sans-serif"
CD_GROUP_WIDTH = 2.5
CD_GROUP_SPACING = 0.3
CD_LABEL_SPACING = 0.75
# How far beyond the ends of the axis the lines to the names reach, in rank units.
CD_LINE_OVERHANG = 0.25
COLOR_SCHEME = "color"
GRAY_SCHEME = "gray"
# ColorBrewer's RdBu with 7 classes: from a large effect with the pivot worse (red) to a large one
# with it better (blue), a light neutral gray for a negligible one.
EFFECT_COLORS = ("#b2182b", "#ef8a62", "#fddbc7", "#f7f7f7", "#d1e5f0", "#67a9cf", "#2166ac")
# For black-and-white printing: the larger the effect, the darker, either way.
EFFECT_GRAYS = ("#525252", "#969696", "#d9d9d9", "#f7f7f7", "#d9d9d9", "#969696", "#525252")


def boxplot_figure(runs: pd.DataFrame, key: str) -> go.Figure:
    """The values of an indicator over the runs, a box per contender, a panel per problem."""
    indicator = indicator_entry(key).short_name
    figure = px.box(
        runs,
        x="contender",
        y=key,
        color="contender",
        facet_col="problem",
        facet_col_wrap=3,
        labels={"contender": "", key: indicator},
    )
    figure.update_yaxes(matches=None, showticklabels=True)
    figure.update_xaxes(showticklabels=False)
    figure.for_each_annotation(lambda a: a.update(text=a.text.split("=", 1)[-1]))
    figure.update_layout(showlegend=True, height=320 * -(-runs["problem"].nunique() // 3))
    return figure


def effect_size_figure(
    comparison: pd.DataFrame, pivot: str, scheme: str = COLOR_SCHEME
) -> go.Figure:
    """The A12 of the pivot against each contender on each problem, as a heatmap.

    The cells are shaded by the magnitude of the effect, as Vargha and Delaney classify it
    (negligible, small, medium, large; `study_stats.magnitude`), not by the raw value: 0.93
    and 0.99 are both a large effect. In color (ColorBrewer's RdBu, safe for color-blind readers),
    blue where the pivot is better and red where it is worse, a light neutral gray for a
    negligible effect; in grays, for printing in black and white, the darker the larger the
    effect, and the direction is the mark of the cell. Each cell has the A12 and the mark of the
    Wilcoxon test (+, =, -).

    Args:
        comparison: What `study_stats.compare_with_pivot` returns.
        pivot: The pivot, for the title.
        scheme: `COLOR_SCHEME` or `GRAY_SCHEME`.

    Returns:
        Problems in rows, contenders in columns.
    """
    marks = {FIRST_BETTER: "+", FIRST_WORSE: "-", NO_DIFFERENCE: "="}
    problems = list(dict.fromkeys(comparison["problem"]))
    contenders = list(dict.fromkeys(comparison["second"]))
    level = comparison.assign(level=comparison["a12"].map(effect_level))
    table = level.pivot(index="problem", columns="second", values="level").reindex(
        index=problems, columns=contenders
    )
    a12 = comparison.pivot(index="problem", columns="second", values="a12").reindex(
        index=problems, columns=contenders
    )
    verdicts = comparison.pivot(index="problem", columns="second", values="verdict").reindex(
        index=problems, columns=contenders
    )
    colors = EFFECT_COLORS if scheme == COLOR_SCHEME else EFFECT_GRAYS
    # One flat band of the colorscale per level, from -3 (large, pivot worse) to 3.
    colorscale = []
    for index, color in enumerate(colors):
        colorscale += [[index / 7, color], [(index + 1) / 7, color]]
    figure = go.Figure(
        go.Heatmap(
            z=table.to_numpy(dtype=float),
            x=contenders,
            y=problems,
            customdata=a12.to_numpy(dtype=float),
            colorscale=colorscale,
            zmin=-3.5,
            zmax=3.5,
            xgap=2,
            ygap=2,
            colorbar={
                "title": "Effect",
                "tickvals": list(range(-3, 4)),
                "ticktext": [
                    "large, worse",
                    "medium, worse",
                    "small, worse",
                    "negligible",
                    "small, better",
                    "medium, better",
                    "large, better",
                ],
            },
            hovertemplate="%{y} · %{x}<br>A12 = %{customdata:.3f}<extra></extra>",
        )
    )
    for row, problem in enumerate(problems):
        for column, contender in enumerate(contenders):
            value = a12.iloc[row, column]
            if pd.isna(value):
                continue
            dark = abs(table.iloc[row, column]) == 3 or (
                scheme == GRAY_SCHEME and abs(table.iloc[row, column]) >= 2
            )
            figure.add_annotation(
                x=contender,
                y=problem,
                text=f"{value:.2f} {marks.get(verdicts.iloc[row, column], '')}",
                showarrow=False,
                font={"color": "white" if dark else "black"},
            )
    figure.update_layout(
        title=f"A12 of {pivot} against each contender",
        yaxis={"autorange": "reversed"},
        height=max(300, 40 * len(problems) + 140),
        plot_bgcolor="white",
    )
    return figure


def effect_level(value: float) -> int:
    """The level of an A12 value, from -3 (a large effect, the pivot worse) to 3 (large, better)."""
    labels = {"negligible": 0, "small": 1, "medium": 2, "large": 3}
    size = labels[magnitude(value)]
    return size if value > 0.5 else -size


def cost_figure(runs: pd.DataFrame) -> go.Figure:
    """The median computing time of a run of each contender on each problem, in seconds."""
    times = runs.groupby(["problem", "contender"], sort=False)["seconds"].median().reset_index()
    figure = px.bar(
        times,
        x="problem",
        y="seconds",
        color="contender",
        barmode="group",
        labels={"seconds": "Median time of a run (s)", "problem": "", "contender": ""},
    )
    figure.update_layout(height=420)
    return figure


def critical_difference_figure(
    ranks: pd.Series, difference: float, groups: list[list[str]], highlight: str | None = None
) -> go.Figure:
    """Demšar's critical difference plot, in the layout papers use.

    An axis of average ranks on top (1, the best, on the left), the critical difference as a
    segment above it, each algorithm hanging from its rank to its name (the better half on the
    left), and between the axis and the names a thin bar joining each group of algorithms that are
    not significantly different, each bar on a row of its own. Black on white, a fixed size and
    font, so that the PNG or PDF of it goes into a paper as it is.

    Args:
        ranks: The average ranks.
        difference: Nemenyi's critical difference.
        groups: The groups of `study_stats.nonsignificant_groups`.
        highlight: An algorithm whose name is written in bold (the pivot), or None.

    Returns:
        The figure.
    """
    ordered = ranks.sort_values(kind="stable")
    count = len(ordered)
    labels = {
        name: (f"<b>{name}</b>" if name == highlight else name) + f" ({rank:.2f})"
        for name, rank in ordered.items()
    }
    half = (count + 1) // 2
    # Vertical layout, in rows of the plot: the CD segment above the axis, the groups' bars
    # below it, then a row for each name of the longer side.
    group_rows = [-0.45 - CD_GROUP_SPACING * index for index in range(len(groups))]
    first_label = (group_rows[-1] if group_rows else -0.2) - 0.55
    label_rows = [first_label - CD_LABEL_SPACING * index for index in range(half)]
    top, bottom = 1.15, label_rows[-1] - 0.35
    # Horizontal layout: room on each side for the longest name, in rank units.
    longest = max(len(f"{name} ({rank:.2f})") for name, rank in ordered.items())
    label_px = longest * CD_FONT_SIZE * 0.5 + 12
    span = max(count - 1, 1)
    pad = label_px * span / max(CD_WIDTH - 2 * label_px - 40, 200) + CD_LINE_OVERHANG
    low, high = 1 - pad, count + pad
    black = {"color": "black", "width": 1}
    figure = go.Figure()
    figure.add_shape(type="line", x0=1, x1=count, y0=0, y1=0, line={**black, "width": 1.5})
    for tick in range(1, count + 1):
        figure.add_shape(type="line", x0=tick, x1=tick, y0=0, y1=0.22, line=black)
        figure.add_annotation(
            x=tick,
            y=0.26,
            text=str(tick),
            showarrow=False,
            yanchor="bottom",
            font={"size": CD_FONT_SIZE, "color": "black"},
        )
        if tick < count:
            figure.add_shape(type="line", x0=tick + 0.5, x1=tick + 0.5, y0=0, y1=0.12, line=black)
    cd_y = 0.95
    figure.add_shape(
        type="line", x0=1, x1=1 + difference, y0=cd_y, y1=cd_y, line={**black, "width": 1.5}
    )
    for end in (1, 1 + difference):
        figure.add_shape(type="line", x0=end, x1=end, y0=cd_y - 0.08, y1=cd_y + 0.08, line=black)
    figure.add_annotation(
        x=1 + difference / 2,
        y=cd_y + 0.1,
        text=f"CD = {difference:.2f}",
        showarrow=False,
        yanchor="bottom",
        font={"size": CD_FONT_SIZE, "color": "black"},
    )
    for position, (name, rank) in enumerate(ordered.items()):
        left = position < half
        row = label_rows[position if left else count - 1 - position]
        edge = 1 - CD_LINE_OVERHANG if left else count + CD_LINE_OVERHANG
        figure.add_shape(type="line", x0=rank, x1=rank, y0=0, y1=row, line=black)
        figure.add_shape(type="line", x0=rank, x1=edge, y0=row, y1=row, line=black)
        figure.add_annotation(
            x=edge,
            y=row,
            text=labels[name],
            showarrow=False,
            xanchor="right" if left else "left",
            xshift=-4 if left else 4,
            font={"size": CD_FONT_SIZE, "color": "black"},
        )
    for row, group in zip(group_rows, groups, strict=False):
        start, end = ordered[group[0]], ordered[group[-1]]
        figure.add_shape(
            type="line",
            x0=start - 0.05,
            x1=end + 0.05,
            y0=row,
            y1=row,
            line={"color": "black", "width": CD_GROUP_WIDTH},
        )
    rows = top - bottom
    figure.update_xaxes(visible=False, range=[low, high], fixedrange=True)
    figure.update_yaxes(visible=False, range=[bottom, top], fixedrange=True)
    figure.update_layout(
        width=CD_WIDTH,
        height=round(rows * CD_ROW_PIXELS) + 20,
        margin={"l": 10, "r": 10, "t": 10, "b": 10},
        plot_bgcolor="white",
        paper_bgcolor="white",
        font={"family": CD_FONT_FAMILY, "size": CD_FONT_SIZE, "color": "black"},
        showlegend=False,
    )
    return figure
