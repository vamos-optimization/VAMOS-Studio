"""Study analysis: the analysis of a comparative study, while it runs or once it has ended.

Adapted from Evolver-Studio's Validation analysis (app_pages/validation_analysis.py and
evolver_studio/validation_view.py): which contender is better, on which problems and by how much,
and their ranking over all the problems. Two ways of comparing: against a pivot (one contender
with each other), or all against all. The statistics are in vamos_studio/study_stats.py, the
charts in vamos_studio/study_figures.py, and the tables in vamos_studio/study_latex.py.
"""

import time

import pandas as pd
import streamlit as st

from vamos_studio import charts, study_figures, study_latex, study_stats, ui
from vamos_studio.backend import runs, study
from vamos_studio.backend.indicators import indicator
from vamos_studio.saes_export import saes_csv

SELECTED_STUDY = "selected_study"
NEW_STUDY_PAGE = "pages/new_study.py"
PIVOT_MODE = "pivot"
ALL_MODE = "all"
MODES = {PIVOT_MODE: "Against a pivot", ALL_MODE: "All against all"}
REFRESH_SECONDS = 2.0
# While a study runs, the analysis is drawn again at most this often, as more runs end.
FULL_REFRESH_SECONDS = 10.0


def label(key: str) -> str:
    entry = indicator(key)
    return f"{entry.short_name} ({'higher' if entry.maximized else 'lower'} is better)"


def choose_study() -> study.Study | None:
    found = {item.study_id: item for item in study.list_studies(runs.runs_directory())}
    if not found:
        st.info("There is no study yet: design one in **Compare › New study**.")
        st.page_link(NEW_STUDY_PAGE, label="Go to New study", icon=":material/science:")
        return None
    if st.session_state.get(SELECTED_STUDY) not in found:
        st.session_state[SELECTED_STUDY] = next(iter(found))
    chosen = st.selectbox(
        "Study", list(found), format_func=lambda key: found[key].label, key=SELECTED_STUDY
    )
    return found[chosen]


def render_progress(chosen: study.Study) -> None:
    """The study's state and progress; while it runs, refreshed, and the analysis with it."""
    if study.state(chosen).active:
        _follow(chosen, study.progress(chosen)[0], time.monotonic())
    else:
        ended, total = study.progress(chosen)
        state = study.state(chosen).value.capitalize()
        st.caption(f"{state}: {ended:,} of {total:,} runs ended.")


@st.fragment(run_every=REFRESH_SECONDS)
def _follow(chosen: study.Study, shown: int, since: float) -> None:
    """The progress of a running study.

    The rest of the page shows the runs that had ended when it was drawn (`shown`): it is drawn
    again when the study ends, and every `FULL_REFRESH_SECONDS` while more runs end.
    """
    state = study.state(chosen)
    ended, total = study.progress(chosen)
    more = ended != shown
    if (more or not state.active) and (
        not state.active or time.monotonic() - since >= FULL_REFRESH_SECONDS
    ):
        st.rerun(scope="app")
    st.progress(ended / total if total else 0.0, text=f"{ended:,} of {total:,} runs ended")
    if st.button("Cancel the study", icon=":material/cancel:"):
        study.cancel(chosen)
        st.rerun(scope="app")


def render_controls(table: pd.DataFrame) -> dict:
    keys = study_stats.indicator_keys(table)
    names = study_stats.contenders(table)
    first, second, third = st.columns(3)
    key = first.selectbox("Indicator", keys, format_func=label, key="studies.indicator")
    mode = second.radio(
        "Compare",
        list(MODES),
        format_func=MODES.get,
        horizontal=True,
        key="studies.mode",
        help="Against a pivot: one contender, such as a tuned configuration, with each other. "
        "All against all: every pair of contenders.",
    )
    pivot = second.selectbox("Pivot", names, key="studies.pivot") if mode == PIVOT_MODE else None
    correction = third.selectbox(
        "Correction for many comparisons",
        list(study_stats.CORRECTIONS),
        format_func=study_stats.CORRECTIONS.get,
        key="studies.correction",
        help="A Wilcoxon test per problem and pair is many tests: at 0.05 some find a difference "
        "by chance. Holm keeps the chance of any false difference below 0.05; "
        "Benjamini-Hochberg the share of false ones among those found, and finds more.",
    )
    aggregation = third.selectbox(
        "Ranks by",
        list(study_stats.AGGREGATIONS),
        format_func=study_stats.AGGREGATIONS.get,
        key="studies.aggregation",
        help="How the runs of a contender on a problem are summarized to rank the contenders "
        "over all the problems.",
    )
    return {
        "key": key,
        "mode": mode,
        "pivot": pivot,
        "correction": correction,
        "aggregation": aggregation,
    }


def comparison_of(table: pd.DataFrame, choice: dict) -> pd.DataFrame:
    if choice["mode"] == PIVOT_MODE:
        return study_stats.compare_with_pivot(
            table, choice["key"], choice["pivot"], correction=choice["correction"]
        )
    return study_stats.compare_all(table, choice["key"], correction=choice["correction"])


def render_verdict(table: pd.DataFrame, comparison: pd.DataFrame, choice: dict) -> None:
    if choice["mode"] == PIVOT_MODE:
        counts = study_stats.verdict_counts(comparison).drop(columns="first")
        counts.columns = ["Against", "Pivot better", "No difference", "Pivot worse"]
        st.markdown(
            f"On how many problems **{choice['pivot']}** is significantly better, not different, "
            "or worse than each other contender (Wilcoxon rank-sum test, 0.05):"
        )
        st.dataframe(counts, hide_index=True)
        return
    names = study_stats.contenders(table)
    st.markdown(
        "On how many problems each contender (row) is significantly better than each other "
        "(column), by the Wilcoxon rank-sum test at 0.05:"
    )
    st.dataframe(study_stats.wins_matrix(comparison, names), width="stretch")


def render_wilcoxon(table: pd.DataFrame, comparison: pd.DataFrame, choice: dict) -> None:
    key = choice["key"]
    st.markdown("**Medians** (interquartile range in the next table), problem by problem:")
    medians = study_stats.medians(table, key)
    best = study_stats.best_contenders(medians, study_stats.maximized(key))
    st.dataframe(
        medians.style.apply(
            lambda row: [
                "font-weight: bold" if column == best[row.name] else "" for column in row.index
            ],
            axis=1,
        ).format("{:.4g}"),
        width="stretch",
    )
    st.dataframe(
        study_stats.interquartile_ranges(table, key).style.format("{:.3g}"), width="stretch"
    )
    st.markdown("**Each comparison:**")
    st.dataframe(comparison, hide_index=True, width="stretch")
    if choice["mode"] == PIVOT_MODE:
        st.plotly_chart(
            study_figures.effect_size_figure(comparison, choice["pivot"]),
            width="stretch",
            key="studies.effect",
        )
        st.download_button(
            "Download the Wilcoxon table (LaTeX)",
            study_latex.wilcoxon_pivot_table(table, key, choice["pivot"], choice["correction"]),
            file_name=f"wilcoxon-{key}.tex",
            mime="application/x-tex",
            icon=":material/download:",
        )


def render_ranking(table: pd.DataFrame, choice: dict) -> None:
    key = choice["key"]
    summary = study_stats.summaries(table, key, choice["aggregation"])
    ranks = study_stats.average_ranks(summary, study_stats.maximized(key))
    problems = len(summary.dropna())
    st.dataframe(ranks.rename("Average rank").to_frame(), width="content")
    friedman = study_stats.friedman_test(summary)
    if friedman is None:
        st.info("The ranking tests need at least three contenders and two problems.")
        return
    iman = study_stats.iman_davenport(friedman, len(ranks), problems)
    st.markdown(
        f"Friedman's test: χ² = {friedman[0]:.3f}, p = {friedman[1]:.3g}. "
        f"Iman and Davenport's: F = {iman[0]:.3f}, p = {iman[1]:.3g}."
    )
    difference = study_stats.critical_difference(len(ranks), problems)
    groups = study_stats.nonsignificant_groups(ranks, difference)
    st.plotly_chart(
        study_figures.critical_difference_figure(ranks, difference, groups, choice["pivot"]),
        key="studies.cd",
    )
    st.caption(
        "Demšar's critical difference plot: contenders joined by a bar are not significantly "
        f"different by Nemenyi's test (CD = {difference:.3f}, α = 0.05)."
    )
    if choice["mode"] == PIVOT_MODE:
        holm = study_stats.holm_against_pivot(ranks, choice["pivot"], problems)
        st.dataframe(holm, hide_index=True)
        st.download_button(
            "Download the ranking table (LaTeX)",
            study_latex.ranking_table(holm, ranks, choice["pivot"], key),
            file_name=f"ranking-{key}.tex",
            mime="application/x-tex",
            icon=":material/download:",
        )


def render_fronts(chosen: study.Study, table: pd.DataFrame, choice: dict) -> None:
    problems = list(dict.fromkeys(table["problem"]))
    problem = st.selectbox("Problem", problems, key="studies.fronts.problem")
    st.caption(f"The median run of each contender by {indicator(choice['key']).short_name}.")
    names = study_stats.contenders(table)
    columns = st.columns(2)
    for index, name in enumerate(names):
        run_id = study_stats.chosen_run(table, choice["key"], problem, name)
        if run_id is None:
            continue
        run = runs.SolveRun(chosen.runs_directory / run_id)
        reference, _ = runs.reference_front_of(run)
        with columns[index % 2]:
            st.markdown(f"**{name}**")
            st.plotly_chart(
                charts.front_figure(runs.result_front(run)[0], reference),
                width="stretch",
                key=f"studies.front.{index}",
            )


def render_runs(chosen: study.Study, table: pd.DataFrame) -> None:
    st.dataframe(table, hide_index=True, width="stretch")
    left, middle, right = st.columns(3)
    left.download_button(
        "Download for SAES (CSV)",
        saes_csv(table),
        file_name=f"{chosen.study_id}-saes.csv",
        mime="text/csv",
        icon=":material/download:",
        help="SAES 2's format: algorithm, instance, metric, run_id, value, maximize.",
    )
    middle.download_button(
        "Download the runs (CSV)",
        table.to_csv(index=False),
        file_name=f"{chosen.study_id}-runs.csv",
        mime="text/csv",
        icon=":material/download:",
    )
    run_id = right.selectbox("Open a run in Results", table["run_id"], key="studies.open")
    if right.button("Open it", icon=":material/insights:"):
        ui.open_run(runs.SolveRun(chosen.runs_directory / run_id))
        st.switch_page(ui.RESULTS)
    st.plotly_chart(study_figures.cost_figure(table), width="stretch", key="studies.cost")


st.title("Study analysis")
chosen = choose_study()
if chosen is None:
    st.stop()
render_progress(chosen)
table = study.runs_table(chosen)
if table.empty:
    st.info("No run of this study has ended with results yet.")
    st.stop()
design = chosen.design
st.caption(
    f"{len(design.contenders)} contenders · {len(design.problems)} problems · "
    f"{design.runs} runs each · {design.max_evaluations:,} evaluations · "
    f"{len(table):,} runs measured"
)
choice = render_controls(table)
comparison = comparison_of(table, choice)
tabs = st.tabs(["Verdict", "Wilcoxon and A12", "Ranking", "Distributions", "Fronts", "Runs"])
with tabs[0]:
    render_verdict(table, comparison, choice)
with tabs[1]:
    render_wilcoxon(table, comparison, choice)
with tabs[2]:
    render_ranking(table, choice)
with tabs[3]:
    st.plotly_chart(
        study_figures.boxplot_figure(table, choice["key"]), width="stretch", key="studies.box"
    )
with tabs[4]:
    render_fronts(chosen, table, choice)
with tabs[5]:
    render_runs(chosen, table)
