"""The statistics of a comparative study: medians, Wilcoxon tests, A12, and ranks over problems.

Adapted from Evolver-Studio (evolver_studio/validation_stats.py), by the same authors.

The input is the table of the study's runs (`backend.study.runs_table`): one row per run of a
contender on a problem, with the columns `contender`, `problem`, `seed`, `run_id`, `seconds` and one
per quality indicator, by its key ("hv", "igd_plus", ...). Lower values are better unless the
indicator is maximized (`indicators.indicator(key).maximized`): "better" below means lower or higher
accordingly.

Two ways of comparing, chosen when analyzing:

- **Against a pivot:** one contender is compared with each of the others, problem by problem: a
  Wilcoxon rank-sum test (the runs are independent samples) says whether the difference is
  significant, and Vargha and Delaney's A12 how large it is.
- **All against all:** every pair of contenders, problem by problem, the same way, with the
  p-values of all the comparisons adjusted together.

Over all the problems at once, the contenders are ranked on each problem by their median, and the
average ranks are compared as Demšar proposes (J. Mach. Learn. Res. 7, 2006): Friedman's test says
whether they differ at all, Nemenyi's critical difference which pairs differ (the critical
difference plot), and Holm's procedure which contenders differ from the pivot.

Nothing here depends on Streamlit.
"""

from __future__ import annotations

from itertools import combinations
from typing import Final

import numpy as np
import pandas as pd
from scipy import stats

from vamos_studio.backend.indicators import available_indicators, indicator

ALPHA: Final = 0.05
# The thresholds of |A12 - 0.5| for a small, a medium and a large effect.
MAGNITUDE_THRESHOLDS: Final = ((0.21, "large"), (0.14, "medium"), (0.06, "small"))
FIRST_BETTER: Final = "better"
FIRST_WORSE: Final = "worse"
NO_DIFFERENCE: Final = "no significant difference"
NO_CORRECTION: Final = "none"
HOLM: Final = "holm"
BENJAMINI_HOCHBERG: Final = "benjamini-hochberg"
CORRECTIONS: Final = {
    HOLM: "Holm",
    BENJAMINI_HOCHBERG: "Benjamini-Hochberg",
    NO_CORRECTION: "None",
}
# How the runs of a contender on a problem are summarized for the ranks over all the problems.
MEDIAN: Final = "median"
MEAN: Final = "mean"
AGGREGATIONS: Final = {MEDIAN: "Median", MEAN: "Mean (as SAES)"}
MEDIAN_RUN: Final = "median"
BEST_RUN: Final = "best"
WORST_RUN: Final = "worst"


def indicator_keys(runs: pd.DataFrame) -> list[str]:
    """The quality indicators of a runs table, by key, in catalogue order."""
    return [entry.key for entry in available_indicators() if entry.key in runs.columns]


def maximized(key: str) -> bool:
    """Whether higher values of the indicator `key` are better."""
    return indicator(key).maximized


def contenders(runs: pd.DataFrame) -> list[str]:
    """The contenders of a runs table, in order of appearance."""
    return list(dict.fromkeys(runs["contender"]))


def medians(runs: pd.DataFrame, key: str) -> pd.DataFrame:
    """The median of an indicator over the runs of each contender on each problem.

    Returns:
        A table with a row per problem and a column per contender, in order of appearance.
    """
    return _grouped(runs, key, lambda values: values.median())


def summaries(runs: pd.DataFrame, key: str, aggregation: str = MEDIAN) -> pd.DataFrame:
    """The median or the mean of an indicator per problem and contender, laid out as `medians`.

    The ranks over all the problems are computed from it: by the median, as Evolver-Studio does,
    or by the mean, as SAES does (with the mean, every statistic of the ranking matches SAES's).
    """
    if aggregation == MEDIAN:
        return medians(runs, key)
    if aggregation == MEAN:
        return _grouped(runs, key, lambda values: values.mean())
    raise ValueError(f"Unknown aggregation: {aggregation}")


def interquartile_ranges(runs: pd.DataFrame, key: str) -> pd.DataFrame:
    """The interquartile range of an indicator, laid out as `medians`."""
    return _grouped(runs, key, lambda values: values.quantile(0.75) - values.quantile(0.25))


def best_contenders(median_table: pd.DataFrame, maximize: bool = False) -> pd.Series:
    """The contender with the best median on each problem (the first one on a tie)."""
    return median_table.idxmax(axis=1) if maximize else median_table.idxmin(axis=1)


def a12(first: np.ndarray, second: np.ndarray, maximize: bool = False) -> float:
    """The probability that a run of `first` is better than one of `second`; ties count one half."""
    first_values = np.asarray(first, dtype=float)[:, None]
    second_values = np.asarray(second, dtype=float)[None, :]
    better = (first_values > second_values if maximize else first_values < second_values).sum()
    ties = (first_values == second_values).sum()
    return float((better + 0.5 * ties) / (first_values.size * second_values.size))


def magnitude(value: float) -> str:
    """The magnitude of an A12 value: negligible, small, medium or large."""
    # Rounded, so that 0.71 is as far from 0.5 as the threshold 0.21 despite floating point.
    distance = round(abs(value - 0.5), 10)
    for threshold, label in MAGNITUDE_THRESHOLDS:
        if distance >= threshold:
            return label
    return "negligible"


def adjust_p_values(p_values: np.ndarray, correction: str = HOLM) -> np.ndarray:
    """Adjust p-values for being many comparisons at once.

    Args:
        p_values: The p-values.
        correction: `NO_CORRECTION`; `HOLM`, Holm's step-down procedure, which keeps the
            probability of any false difference below the significance level; or
            `BENJAMINI_HOCHBERG`, which keeps the expected share of false differences among those
            found below it, and so finds more.

    Returns:
        The adjusted p-values, in the same order.
    """
    p_values = np.asarray(p_values, dtype=float)
    count = len(p_values)
    if correction == NO_CORRECTION or count == 0:
        return p_values.copy()
    if correction == HOLM:
        order = np.argsort(p_values, kind="stable")
        adjusted = np.empty(count)
        running = 0.0
        for step, index in enumerate(order):
            running = max(running, min(1.0, (count - step) * p_values[index]))
            adjusted[index] = running
        return adjusted
    if correction == BENJAMINI_HOCHBERG:
        order = np.argsort(p_values, kind="stable")[::-1]
        adjusted = np.empty(count)
        running = 1.0
        for position, index in enumerate(order):
            rank = count - position
            running = min(running, p_values[index] * count / rank)
            adjusted[index] = min(1.0, running)
        return adjusted
    raise ValueError(f"Unknown correction: {correction}")


def compare_pairs(
    runs: pd.DataFrame,
    key: str,
    pairs: list[tuple[str, str]],
    alpha: float = ALPHA,
    correction: str = HOLM,
) -> pd.DataFrame:
    """Compare each pair of contenders on each problem: Wilcoxon rank-sum test and A12.

    The p-values of all the comparisons are adjusted together (`adjust_p_values`), and the verdicts
    follow the adjusted ones.

    Args:
        runs: The runs table.
        key: The indicator.
        pairs: The pairs (first, second) to compare.
        alpha: The significance level.
        correction: How the p-values are adjusted for being many.

    Returns:
        One row per problem and pair, with the columns `problem`, `first`, `second`,
        `first_median`, `second_median`, `p_value`, `adjusted_p_value`, `a12` (that the first is
        better), `magnitude` and `verdict` (`FIRST_BETTER`, `FIRST_WORSE` or `NO_DIFFERENCE`).
    """
    maximize = maximized(key)
    rows = []
    for problem, problem_runs in runs.groupby("problem", sort=False):
        for first, second in pairs:
            first_values = _values(problem_runs, first, key)
            second_values = _values(problem_runs, second, key)
            if first_values.size == 0 or second_values.size == 0:
                continue
            effect = a12(first_values, second_values, maximize)
            rows.append(
                {
                    "problem": problem,
                    "first": first,
                    "second": second,
                    "first_median": float(np.median(first_values)),
                    "second_median": float(np.median(second_values)),
                    "p_value": _rank_sum_p_value(first_values, second_values),
                    "a12": effect,
                    "magnitude": magnitude(effect),
                }
            )
    columns = [
        "problem",
        "first",
        "second",
        "first_median",
        "second_median",
        "p_value",
        "adjusted_p_value",
        "a12",
        "magnitude",
        "verdict",
    ]
    table = pd.DataFrame(
        rows, columns=[c for c in columns if c not in ("adjusted_p_value", "verdict")]
    )
    table.insert(6, "adjusted_p_value", adjust_p_values(table["p_value"].to_numpy(), correction))
    table["verdict"] = [
        _verdict(p, effect, alpha) for p, effect in zip(table["adjusted_p_value"], table["a12"])
    ]
    return table[columns]


def compare_with_pivot(
    runs: pd.DataFrame,
    key: str,
    pivot: str,
    alpha: float = ALPHA,
    correction: str = HOLM,
) -> pd.DataFrame:
    """Compare the pivot with each other contender on each problem (`compare_pairs`)."""
    others = [name for name in contenders(runs) if name != pivot]
    return compare_pairs(runs, key, [(pivot, other) for other in others], alpha, correction)


def compare_all(
    runs: pd.DataFrame, key: str, alpha: float = ALPHA, correction: str = HOLM
) -> pd.DataFrame:
    """Compare every pair of contenders on each problem (`compare_pairs`)."""
    return compare_pairs(runs, key, list(combinations(contenders(runs), 2)), alpha, correction)


def verdict_counts(comparison: pd.DataFrame) -> pd.DataFrame:
    """On how many problems the first of each pair is better, not different, or worse.

    Returns:
        A row per pair (`first`, `second`), with the columns `better`, `equal` and `worse`.
    """
    counts = (
        comparison.groupby(["first", "second", "verdict"], sort=False)
        .size()
        .unstack(fill_value=0)
        .reindex(columns=[FIRST_BETTER, NO_DIFFERENCE, FIRST_WORSE], fill_value=0)
    )
    counts.columns = ["better", "equal", "worse"]
    return counts.reset_index()


def wins_matrix(comparison: pd.DataFrame, names: list[str]) -> pd.DataFrame:
    """On how many problems each contender (row) is significantly better than each other (column).

    Args:
        comparison: The table `compare_all` returns.
        names: The contenders, in the order of the rows and columns.

    Returns:
        A square table of counts; the diagonal is empty.
    """
    matrix = pd.DataFrame(0, index=names, columns=names, dtype=float)
    for row in comparison.itertuples():
        if row.verdict == FIRST_BETTER:
            matrix.loc[row.first, row.second] += 1
        elif row.verdict == FIRST_WORSE:
            matrix.loc[row.second, row.first] += 1
    for name in names:
        matrix.loc[name, name] = np.nan
    return matrix


def average_ranks(median_table: pd.DataFrame, maximize: bool = False) -> pd.Series:
    """The average rank (1 is the best) of each contender over the problems, best first.

    Problems where a contender has no value are left out; ties share the average of their ranks.
    """
    complete = median_table.dropna()
    ranks = complete.rank(axis=1, ascending=not maximize, method="average")
    return ranks.mean().sort_values(kind="stable")


def friedman_test(median_table: pd.DataFrame) -> tuple[float, float] | None:
    """Friedman's test of whether the contenders differ over the problems: statistic, p-value.

    None with fewer than three contenders or two problems, when the test is not defined.
    """
    complete = median_table.dropna()
    if complete.shape[1] < 3 or complete.shape[0] < 2:
        return None
    if (complete.nunique(axis=1) == 1).all():
        return 0.0, 1.0
    result = stats.friedmanchisquare(*(complete[column] for column in complete.columns))
    return float(result.statistic), float(result.pvalue)


def iman_davenport(
    friedman: tuple[float, float], contenders: int, problems: int
) -> tuple[float, float]:
    """Iman and Davenport's F statistic from Friedman's, and its p-value.

    A less conservative version of Friedman's test, which Demšar recommends (and SAES reports).
    """
    statistic = friedman[0]
    denominator = problems * (contenders - 1) - statistic
    if denominator <= 1e-12:
        return (float("inf"), 0.0) if statistic > 0 else (0.0, 1.0)
    f_value = (problems - 1) * statistic / denominator
    p_value = stats.f.sf(f_value, contenders - 1, (contenders - 1) * (problems - 1))
    return float(f_value), float(p_value)


def critical_difference(contenders: int, problems: int, alpha: float = ALPHA) -> float:
    """Nemenyi's critical difference of average ranks, as in Demšar's critical difference plot."""
    q_alpha = stats.studentized_range.ppf(1 - alpha, contenders, np.inf) / np.sqrt(2)
    return float(q_alpha * np.sqrt(contenders * (contenders + 1) / (6.0 * problems)))


def nonsignificant_groups(ranks: pd.Series, difference: float) -> list[list[str]]:
    """The groups of contenders whose average ranks differ by less than the critical difference.

    These are the bars of a critical difference plot: the contenders joined by one are not
    significantly different. Only the largest groups are kept, from the best ranked.
    """
    ordered = ranks.sort_values(kind="stable")
    names = list(ordered.index)
    values = ordered.to_numpy()
    groups: list[list[str]] = []
    last_end = -1
    for start in range(len(values)):
        end = start
        while end + 1 < len(values) and values[end + 1] - values[start] < difference:
            end += 1
        if end > start and end > last_end:
            groups.append(names[start : end + 1])
            last_end = end
    return groups


def holm_against_pivot(
    ranks: pd.Series, pivot: str, problems: int, alpha: float = ALPHA
) -> pd.DataFrame:
    """Holm's procedure: which contenders' average ranks differ from the pivot's.

    Each contender is compared with the pivot by z = (R_i - R_pivot) / sqrt(k(k + 1) / 6N).

    Returns:
        One row per other contender, in the order of the ranks: `contender`, `rank`, `z`,
        `p_value`, `adjusted_p_value` and `significant`; empty when the pivot is not ranked.
    """
    columns = ["contender", "rank", "z", "p_value", "adjusted_p_value", "significant"]
    if pivot not in ranks.index or len(ranks) < 2 or problems < 1:
        return pd.DataFrame(columns=columns)
    count = len(ranks)
    error = np.sqrt(count * (count + 1) / (6.0 * problems))
    others = ranks.drop(pivot)
    z = (others - ranks[pivot]) / error
    p_values = 2 * stats.norm.sf(np.abs(z))
    adjusted = adjust_p_values(p_values, HOLM)
    return pd.DataFrame(
        {
            "contender": others.index,
            "rank": others.to_numpy(),
            "z": z.to_numpy(),
            "p_value": p_values,
            "adjusted_p_value": adjusted,
            "significant": adjusted < alpha,
        },
        columns=columns,
    )


def chosen_run(
    runs: pd.DataFrame, key: str, problem: str, contender: str, which: str = MEDIAN_RUN
) -> str | None:
    """The run of a contender on a problem that shows it: its median, best or worst.

    The median run is an actual run: with an even number of runs, the better of the two middle
    ones.

    Returns:
        The run's identifier, or None when the contender has no run with a value on the problem.
    """
    mask = (runs["problem"] == problem) & (runs["contender"] == contender)
    values = runs.loc[mask, ["run_id", key]].dropna()
    if values.empty:
        return None
    ordered = values.sort_values(key, ascending=not maximized(key), kind="stable")
    position = {BEST_RUN: 0, WORST_RUN: len(ordered) - 1}.get(which, (len(ordered) - 1) // 2)
    return str(ordered["run_id"].iloc[position])


def _grouped(runs: pd.DataFrame, key: str, statistic) -> pd.DataFrame:
    problems = list(dict.fromkeys(runs["problem"]))
    table = pd.DataFrame(index=problems, columns=contenders(runs), dtype=float)
    for (problem, contender), values in runs.groupby(["problem", "contender"], sort=False):
        table.loc[problem, contender] = statistic(values[key])
    return table


def _values(problem_runs: pd.DataFrame, contender: str, key: str) -> np.ndarray:
    values = problem_runs.loc[problem_runs["contender"] == contender, key]
    return values.dropna().to_numpy(dtype=float)


def _rank_sum_p_value(first: np.ndarray, second: np.ndarray) -> float:
    """The two-sided p-value of a Wilcoxon rank-sum test, 1 when all the values are equal."""
    combined = np.concatenate([first, second])
    if np.all(combined == combined[0]):
        return 1.0
    return float(stats.mannwhitneyu(first, second, alternative="two-sided").pvalue)


def _verdict(p_value: float, effect: float, alpha: float) -> str:
    if p_value >= alpha or effect == 0.5:
        return NO_DIFFERENCE
    return FIRST_BETTER if effect > 0.5 else FIRST_WORSE
