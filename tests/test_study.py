"""Tests for comparative studies: their design, their runs and their indicators."""

import dataclasses

import pytest
from conftest import wait_until

from vamos_studio.backend import study
from vamos_studio.backend.indicators import APPROXIMATE
from vamos_studio.backend.series import SeriesState
from vamos_studio.backend.upstream.vamos_bridge import builtin_space


def contender(name: str, algorithm: str = "nsgaii", **changes) -> study.Contender:
    space = builtin_space(algorithm, "real")
    values = space.configuration(space.default_values() | changes, complete=True).values
    return study.Contender(name, algorithm, dict(values))


def design(**changes) -> study.StudyDesign:
    values = {
        "problems": (study.StudyProblem("zdt1", "ZDT1"), study.StudyProblem("zdt2", "ZDT2")),
        "contenders": (
            contender("NSGA-II"),
            contender("NSGA-II BLX", crossover="blx_alpha"),
        ),
        "encoding": "real",
        "max_evaluations": 1000,
        "runs": 3,
        "seed": 5,
        "pop_size": 40,
        "parallel": 4,
    }
    return study.StudyDesign(**(values | changes))


def wait_for_study(chosen: study.Study) -> SeriesState:
    wait_until(lambda: not study.state(chosen).active, timeout=240)
    return study.state(chosen)


class TestDesign:
    def test_should_count_the_runs_and_evaluations(self):
        # Act
        chosen = design()

        # Assert
        assert chosen.task_count == 2 * 2 * 3
        assert chosen.total_evaluations == 12 * 1000
        assert list(chosen.seeds) == [5, 6, 7]

    @pytest.mark.parametrize(
        ("changes", "message"),
        [
            ({"contenders": (contender("Alone"),)}, "at least two contenders"),
            ({"runs": 1}, "at least 2 runs"),
            ({"problems": ()}, "at least one problem"),
            ({"contenders": (contender("Same"), contender("Same"))}, "distinct names"),
            (
                {"problems": (study.StudyProblem("zdt1", "ZDT1", reference_front="none"),)},
                "needs a reference front",
            ),
            (
                {"encoding": "binary", "contenders": (contender("N"), contender("A", "agemoea"))},
                "A cannot solve binary problems",
            ),
        ],
    )
    def test_should_say_what_is_wrong(self, changes, message):
        # Act
        found = study.validate(design(**changes))

        # Assert
        assert any(message in text for text in found), found

    def test_should_give_every_contender_the_common_population(self):
        # Arrange
        chosen = design()

        # Act
        request = study.request_of(chosen, chosen.contenders[1], chosen.problems[0], 6)

        # Assert
        assert request.configuration["pop_size"] == 40
        assert request.configuration["crossover"] == "blx_alpha"
        assert request.seed == 6 and request.max_evaluations == 1000

    def test_should_keep_each_contenders_population_without_a_common_one(self):
        # Arrange
        chosen = design(contenders=(contender("A", pop_size=60), contender("B", pop_size=80)))
        chosen = dataclasses.replace(chosen, pop_size=None)

        # Act
        sizes = [
            study.request_of(chosen, item, chosen.problems[0], 5).configuration["pop_size"]
            for item in chosen.contenders
        ]

        # Assert
        assert sizes == [60, 80]

    def test_should_read_back_the_design_it_wrote(self):
        # Arrange
        chosen = design(hv=APPROXIMATE)

        # Act / Assert
        assert study.StudyDesign.from_dict(chosen.to_dict()) == chosen


class TestRuns:
    def test_should_run_every_contender_on_every_problem_and_measure_each_run(self, tmp_path):
        # Act
        chosen = study.launch(design(), tmp_path, title="A small study")
        final = wait_for_study(chosen)
        table = study.runs_table(chosen)

        # Assert
        assert final == SeriesState.FINISHED
        assert study.progress(chosen) == (12, 12)
        assert len(table) == 12
        assert set(table["contender"]) == {"NSGA-II", "NSGA-II BLX"}
        assert set(table["problem"]) == {"ZDT1", "ZDT2"}
        assert table["hv"].between(0, 1).all() and (table["igd_plus"] >= 0).all()
        assert (chosen.directory / study.INDICATORS_FILE).is_file()
        assert study.list_studies(tmp_path)[0].label == f"A small study ({chosen.study_id})"

    def test_should_stop_launching_runs_when_cancelled(self, tmp_path):
        # Arrange
        chosen = study.launch(
            design(max_evaluations=200000, runs=4, parallel=1), tmp_path, title="Long"
        )
        wait_until(
            lambda: (
                study.progress(chosen)[0] > 0
                or any(task.state == "running" for task in study.tasks(chosen))
            ),
            timeout=60,
        )

        # Act
        study.cancel(chosen)
        final = wait_for_study(chosen)

        # Assert
        assert final == SeriesState.CANCELLED
        assert sum(task.state == "not started" for task in study.tasks(chosen)) > 0

    def test_should_refuse_an_invalid_design(self, tmp_path):
        # Act / Assert
        with pytest.raises(ValueError, match="at least two contenders"):
            study.launch(design(contenders=(contender("Alone"),)), tmp_path)
        assert not (tmp_path / study.STUDIES_DIRECTORY).exists()
