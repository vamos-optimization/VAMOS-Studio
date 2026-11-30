"""Tests for the exports of a comparative study: the LaTeX tables and SAES 2's CSV file."""

import pandas as pd
import pytest

from vamos_studio.saes_export import COLUMNS, saes_csv, saes_table
from vamos_studio.study_latex import ranking_table, wilcoxon_pivot_table
from vamos_studio.study_stats import average_ranks, holm_against_pivot, medians

LOW = [0.10, 0.11, 0.12, 0.13, 0.14, 0.15, 0.16, 0.17, 0.18, 0.19]
HIGH = [value + 1 for value in LOW]


@pytest.fixture
def runs() -> pd.DataFrame:
    values = {
        ("ZDT1", "tuned"): LOW,
        ("ZDT1", "NSGA_II"): HIGH,
        ("ZDT4", "tuned"): HIGH,
        ("ZDT4", "NSGA_II"): LOW,
        ("DTLZ2", "tuned"): LOW,
        ("DTLZ2", "NSGA_II"): LOW,
    }
    return pd.DataFrame(
        [
            {
                "contender": contender,
                "problem": problem,
                "seed": seed,
                "run_id": f"{problem}-{contender}-{seed}",
                "seconds": 1.0,
                "igd_plus": value,
                "hv": 1 - value,
            }
            for (problem, contender), run_values in values.items()
            for seed, value in enumerate(run_values, start=1)
        ]
    )


class TestWilcoxonPivotTable:
    def test_should_write_a_document_with_the_pivot_last_and_the_marks_counted(self, runs):
        # Act
        latex = wilcoxon_pivot_table(runs, "igd_plus", "tuned")

        # Assert
        assert latex.startswith(r"\documentclass{article}") and latex.endswith("\\end{document}\n")
        assert r" & NSGA\_II & tuned \\ \hline" in latex
        assert r"\textbf{1} / \textbf{1} / \textbf{1}" in latex
        assert "IGD+. Median and interquartile range (lower is better)" in latex

    def test_should_follow_a_maximized_indicator(self, runs):
        # Act
        latex = wilcoxon_pivot_table(runs, "hv", "tuned")

        # Assert
        assert "HV. Median and interquartile range (higher is better)" in latex


class TestRankingTable:
    def test_should_list_the_average_ranks_and_holms_p_values(self, runs):
        # Arrange
        ranks = average_ranks(medians(runs, "igd_plus"))
        holm = holm_against_pivot(ranks, "tuned", problems=3)

        # Act
        latex = ranking_table(holm, ranks, "tuned", "igd_plus")

        # Assert
        assert r"Algorithm & Average rank & $p$-value & Holm $p$-value \\ \hline" in latex
        assert r"tuned & 1.50 & -- & -- \\" in latex


class TestSaesExport:
    def test_should_write_one_row_per_run_and_indicator_in_saes_2s_columns(self, runs):
        # Act
        table = saes_table(runs)

        # Assert
        assert tuple(table.columns) == COLUMNS
        assert len(table) == 2 * len(runs)
        assert set(table["metric"]) == {"HV", "IGD+"}
        assert table.loc[table["metric"] == "HV", "maximize"].all()
        assert not table.loc[table["metric"] == "IGD+", "maximize"].any()

    def test_should_write_a_csv_with_a_header(self, runs):
        # Act / Assert
        assert saes_csv(runs).splitlines()[0] == ",".join(COLUMNS)
