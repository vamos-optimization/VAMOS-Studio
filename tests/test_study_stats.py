"""Tests for the statistics of a comparative study (adapted from Evolver-Studio's)."""

import numpy as np
import pandas as pd
import pytest

from vamos_studio.study_stats import (
    BENJAMINI_HOCHBERG,
    BEST_RUN,
    FIRST_BETTER,
    FIRST_WORSE,
    HOLM,
    MEAN,
    MEDIAN_RUN,
    NO_CORRECTION,
    NO_DIFFERENCE,
    WORST_RUN,
    a12,
    adjust_p_values,
    average_ranks,
    best_contenders,
    chosen_run,
    compare_all,
    compare_with_pivot,
    critical_difference,
    friedman_test,
    holm_against_pivot,
    iman_davenport,
    indicator_keys,
    interquartile_ranges,
    magnitude,
    medians,
    nonsignificant_groups,
    summaries,
    verdict_counts,
    wins_matrix,
)

LOW = [0.10, 0.11, 0.12, 0.13, 0.14, 0.15, 0.16, 0.17, 0.18, 0.19]
HIGH = [value + 1 for value in LOW]


def _runs(values: dict[tuple[str, str], list[float]], key: str = "igd_plus") -> pd.DataFrame:
    """A runs table from {(problem, contender): the value of each run of indicator `key`}."""
    rows = [
        {
            "contender": contender,
            "problem": problem,
            "seed": seed,
            "run_id": f"{problem}-{contender}-{seed}",
            "seconds": 1.0,
            key: value,
        }
        for (problem, contender), run_values in values.items()
        for seed, value in enumerate(run_values, start=1)
    ]
    return pd.DataFrame(rows)


def _median_table() -> pd.DataFrame:
    """Five problems and four algorithms; lower is better; B and D tie on P1 and P2."""
    return pd.DataFrame(
        {
            "A": [0.1, 0.1, 0.1, 0.1, 0.1],
            "B": [0.3, 0.3, 0.2, 0.2, 0.2],
            "C": [0.9, 0.9, 0.9, 0.9, 0.9],
            "D": [0.3, 0.3, 0.4, 0.4, 0.4],
        },
        index=["P1", "P2", "P3", "P4", "P5"],
    )


class TestA12:
    def test_should_be_one_when_the_first_is_always_lower(self):
        # Act / Assert
        assert a12(LOW, HIGH) == 1.0

    def test_should_be_zero_when_the_first_is_always_higher(self):
        # Act / Assert
        assert a12(HIGH, LOW) == 0.0

    def test_should_count_higher_values_as_better_for_a_maximized_indicator(self):
        # Act / Assert
        assert a12(HIGH, LOW, maximize=True) == 1.0

    def test_should_count_ties_as_one_half(self):
        # Act / Assert
        assert a12([1.0, 1.0], [1.0, 1.0]) == 0.5

    @pytest.mark.parametrize(
        ("value", "label"),
        [(0.5, "negligible"), (0.57, "small"), (0.64, "medium"), (0.71, "large"), (0.29, "large")],
    )
    def test_should_label_the_magnitude_by_its_distance_from_one_half(self, value, label):
        # Act / Assert
        assert magnitude(value) == label


class TestSummaryTables:
    @pytest.fixture
    def runs(self) -> pd.DataFrame:
        return _runs(
            {
                ("P1", "A"): [1.0, 2.0, 3.0, 4.0],
                ("P1", "B"): [5.0, 6.0, 7.0, 8.0],
                ("P2", "A"): [9.0, 9.0, 9.0, 9.0],
                ("P2", "B"): [1.0, 1.0, 1.0, 1.0],
            }
        )

    def test_should_give_the_median_per_problem_and_contender(self, runs):
        # Act
        table = medians(runs, "igd_plus")

        # Assert
        assert table.loc["P1", "A"] == 2.5 and table.loc["P2", "B"] == 1.0
        assert list(table.columns) == ["A", "B"]

    def test_should_give_the_interquartile_range(self, runs):
        # Act / Assert
        assert interquartile_ranges(runs, "igd_plus").loc["P1", "A"] == pytest.approx(1.5)

    def test_should_pick_the_best_median_per_problem(self, runs):
        # Act / Assert
        assert list(best_contenders(medians(runs, "igd_plus"))) == ["A", "B"]
        assert list(best_contenders(medians(runs, "igd_plus"), maximize=True)) == ["B", "A"]

    def test_should_list_the_indicators_of_the_table(self, runs):
        # Act / Assert
        assert indicator_keys(runs) == ["igd_plus"]


class TestCompareWithPivot:
    @pytest.fixture
    def comparison(self) -> pd.DataFrame:
        runs = _runs(
            {
                ("P1", "tuned"): LOW,
                ("P1", "worse"): HIGH,
                ("P1", "same"): LOW,
                ("P2", "tuned"): HIGH,
                ("P2", "worse"): LOW,
                ("P2", "same"): HIGH,
            }
        )
        return compare_with_pivot(runs, "igd_plus", "tuned", correction=NO_CORRECTION)

    def test_should_compare_the_pivot_with_each_other_contender_on_each_problem(self, comparison):
        # Act / Assert
        assert len(comparison) == 4
        assert set(comparison["first"]) == {"tuned"}

    def test_should_say_the_pivot_is_better_when_significantly_lower(self, comparison):
        # Act
        row = comparison[(comparison["problem"] == "P1") & (comparison["second"] == "worse")]

        # Assert
        assert row.iloc[0]["verdict"] == FIRST_BETTER
        assert row.iloc[0]["a12"] == 1.0 and row.iloc[0]["magnitude"] == "large"

    def test_should_say_the_pivot_is_worse_when_significantly_higher(self, comparison):
        # Act
        row = comparison[(comparison["problem"] == "P2") & (comparison["second"] == "worse")]

        # Assert
        assert row.iloc[0]["verdict"] == FIRST_WORSE

    def test_should_find_no_difference_between_equal_samples(self, comparison):
        # Act
        rows = comparison[comparison["second"] == "same"]

        # Assert
        assert (rows["verdict"] == NO_DIFFERENCE).all()

    def test_should_follow_a_maximized_indicator(self):
        # Arrange
        runs = _runs({("P1", "tuned"): HIGH, ("P1", "other"): LOW}, key="hv")

        # Act
        row = compare_with_pivot(runs, "hv", "tuned").iloc[0]

        # Assert
        assert row["verdict"] == FIRST_BETTER

    def test_should_count_the_verdicts_per_pair(self, comparison):
        # Act
        counts = verdict_counts(comparison).set_index("second")

        # Assert
        assert counts.loc["worse"].tolist() == ["tuned", 1, 0, 1]
        assert counts.loc["same"].tolist() == ["tuned", 0, 2, 0]

    def test_should_decide_the_verdicts_on_the_adjusted_p_values(self):
        # Arrange: a difference on one problem, significant alone, not among many comparisons
        values = {("P1", "tuned"): LOW, ("P1", "A"): [v + 0.05 for v in LOW]}
        for index in range(2, 21):
            values[(f"P{index}", "tuned")] = LOW
            values[(f"P{index}", "A")] = LOW
        runs = _runs(values)

        # Act
        alone = compare_with_pivot(runs, "igd_plus", "tuned", correction=NO_CORRECTION)
        corrected = compare_with_pivot(runs, "igd_plus", "tuned", correction=HOLM)

        # Assert
        assert alone.iloc[0]["verdict"] == FIRST_BETTER
        assert corrected.iloc[0]["verdict"] == NO_DIFFERENCE


class TestAllAgainstAll:
    @pytest.fixture
    def runs(self) -> pd.DataFrame:
        return _runs(
            {
                ("P1", "A"): LOW,
                ("P1", "B"): HIGH,
                ("P1", "C"): [v + 2 for v in LOW],
                ("P2", "A"): LOW,
                ("P2", "B"): HIGH,
                ("P2", "C"): LOW,
            }
        )

    def test_should_compare_every_pair_on_every_problem(self, runs):
        # Act
        comparison = compare_all(runs, "igd_plus")

        # Assert
        pairs = set(zip(comparison["first"], comparison["second"], strict=True))
        assert pairs == {("A", "B"), ("A", "C"), ("B", "C")}
        assert len(comparison) == 2 * 3

    def test_should_count_the_wins_of_each_contender_over_each_other(self, runs):
        # Act
        wins = wins_matrix(compare_all(runs, "igd_plus"), ["A", "B", "C"])

        # Assert: A beats B on both problems and C on P1; C beats B on P2 only
        assert wins.loc["A", "B"] == 2 and wins.loc["A", "C"] == 1
        assert wins.loc["B", "A"] == 0 and wins.loc["C", "B"] == 1 and wins.loc["B", "C"] == 1
        assert np.isnan(wins.loc["A", "A"])


class TestRanking:
    def test_should_average_the_ranks_of_each_problem_best_first(self):
        # Act
        ranks = average_ranks(_median_table())

        # Assert: ties share the average of their ranks (B and D are 2.5 on P1 and P2)
        assert list(ranks.index) == ["A", "B", "D", "C"]
        assert ranks["B"] == pytest.approx((2.5 + 2.5 + 2 + 2 + 2) / 5)

    def test_should_rank_the_highest_first_for_a_maximized_indicator(self):
        # Act / Assert
        assert list(average_ranks(_median_table(), maximize=True).index)[0] == "C"

    def test_should_find_a_difference_with_friedman(self):
        # Act
        result = friedman_test(_median_table())

        # Assert
        assert result is not None and result[1] < 0.05

    def test_should_not_apply_friedman_to_two_algorithms(self):
        # Act / Assert
        assert friedman_test(_median_table()[["A", "B"]]) is None

    def test_should_compute_the_critical_difference_of_demsar(self):
        # Act: Demšar's q(0.05) is 2.569 for four algorithms
        difference = critical_difference(4, 5)

        # Assert
        assert difference == pytest.approx(2.569 * np.sqrt(4 * 5 / (6 * 5)), abs=1e-3)

    def test_should_join_the_algorithms_closer_than_the_critical_difference(self):
        # Act
        groups = nonsignificant_groups(pd.Series({"A": 1.0, "B": 1.5, "C": 3.0, "D": 3.4}), 1.0)

        # Assert
        assert groups == [["A", "B"], ["C", "D"]]

    def test_should_adjust_the_comparisons_with_the_pivot_with_holm(self):
        # Act
        holm = holm_against_pivot(pd.Series({"A": 1.0, "B": 1.4, "C": 3.6}), "A", problems=20)

        # Assert
        by_name = holm.set_index("contender")
        assert by_name.loc["C", "adjusted_p_value"] == pytest.approx(
            min(1.0, 2 * by_name.loc["C", "p_value"])
        )
        assert bool(by_name.loc["C", "significant"]) and not bool(by_name.loc["B", "significant"])


class TestMultipleComparisons:
    P_VALUES = np.array([0.01, 0.04, 0.03, 0.20])

    def test_should_leave_the_p_values_as_they_are_without_correction(self):
        # Act / Assert
        assert list(adjust_p_values(self.P_VALUES, NO_CORRECTION)) == list(self.P_VALUES)

    def test_should_adjust_with_holm(self):
        # Act / Assert
        assert adjust_p_values(self.P_VALUES, HOLM) == pytest.approx([0.04, 0.09, 0.09, 0.20])

    def test_should_adjust_with_benjamini_hochberg(self):
        # Act / Assert
        assert adjust_p_values(self.P_VALUES, BENJAMINI_HOCHBERG) == pytest.approx(
            [0.04, 0.04 * 4 / 3, 0.04 * 4 / 3, 0.20]
        )


class TestChosenRun:
    @pytest.fixture
    def runs(self) -> pd.DataFrame:
        return _runs({("P1", "A"): [0.4, 0.1, 0.3, 0.2]})

    def test_should_choose_the_better_of_the_two_middle_runs_as_the_median(self, runs):
        # Act / Assert: sorted 0.1, 0.2, 0.3, 0.4 (seeds 2, 4, 3, 1); the median is 0.2
        assert chosen_run(runs, "igd_plus", "P1", "A", MEDIAN_RUN) == "P1-A-4"

    def test_should_choose_the_best_and_the_worst_run(self, runs):
        # Act / Assert
        assert chosen_run(runs, "igd_plus", "P1", "A", BEST_RUN) == "P1-A-2"
        assert chosen_run(runs, "igd_plus", "P1", "A", WORST_RUN) == "P1-A-1"

    def test_should_choose_none_for_a_contender_without_runs(self, runs):
        # Act / Assert
        assert chosen_run(runs, "igd_plus", "P1", "B") is None


class TestAsSaes:
    """With the mean per problem, the ranking matches SAES 2.1.1 (checked on the same data)."""

    @pytest.fixture
    def runs(self) -> pd.DataFrame:
        rng = np.random.default_rng(7)
        shifts = {"A": 0.0, "B": 0.02, "C": 0.04, "D": 0.05, "E": 0.01}
        values = {}
        for index in range(12):
            base = rng.random()
            for name, shift in shifts.items():
                values[(f"P{index}", name)] = list(base + shift + rng.normal(0, 0.03, 15))
        return _runs(values)

    def test_should_rank_and_test_as_saes(self, runs):
        # Act
        table = summaries(runs, "igd_plus", MEAN)
        ranks = average_ranks(table)
        friedman = friedman_test(table)
        difference = critical_difference(len(ranks), len(table))

        # Assert: SAES's FriedmanNemenyiTest on the same values
        assert list(ranks.index) == ["A", "E", "B", "C", "D"]
        assert friedman is not None and friedman[0] == pytest.approx(43.1333, abs=1e-3)
        assert difference == pytest.approx(1.76077, abs=1e-4)
        assert nonsignificant_groups(ranks, difference) == [["A", "E", "B"], ["B", "C"], ["C", "D"]]
        assert iman_davenport(friedman, 5, 12)[0] == pytest.approx(97.4932, abs=1e-3)
