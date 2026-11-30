"""Tests for the pages of comparative studies: New study and Study analysis (AppTest)."""

from pathlib import Path

from conftest import wait_until
from streamlit.testing.v1 import AppTest

from vamos_studio.backend import runs, study

APP = str(Path(__file__).resolve().parent.parent / "app.py")
NEW_STUDY, STUDIES = "pages/new_study.py", "pages/studies.py"


def open_page(page: str) -> AppTest:
    app = AppTest.from_file(APP, default_timeout=120).run()
    return app.switch_page(page).run()


def add_contender(app: AppTest, algorithm: str) -> AppTest:
    box = next(item for item in app.selectbox if item.key == "new_study.algorithm")
    box.select_index(box.options.index(algorithm)).run()
    next(button for button in app.button if button.label == "Add the contender").click().run()
    return app


def design_and_launch(app: AppTest) -> AppTest:
    next(item for item in app.multiselect if item.label == "Problems").set_value(
        ["ZDT1", "ZDT2"]
    ).run()
    add_contender(app, "NSGA-II")
    add_contender(app, "SMS-EMOA")
    add_contender(app, "MOEA/D")
    next(item for item in app.number_input if item.label == "Evaluations per run").set_value(
        600
    ).run()
    next(item for item in app.number_input if item.label == "Independent runs").set_value(3).run()
    next(item for item in app.text_input if item.label == "Name of the study").set_value(
        "Three algorithms"
    ).run()
    next(button for button in app.button if button.label == "Launch the study").click().run()
    return app


class TestNewStudy:
    def test_should_not_launch_without_two_contenders(self, tmp_path, monkeypatch):
        # Arrange
        monkeypatch.setenv(runs.RUNS_DIRECTORY_ENV, str(tmp_path))
        app = open_page(NEW_STUDY)

        # Act
        next(item for item in app.multiselect if item.label == "Problems").set_value(["ZDT1"]).run()
        add_contender(app, "NSGA-II")

        # Assert
        assert not app.exception
        assert next(b for b in app.button if b.label == "Launch the study").disabled

    def test_should_launch_a_study_and_analyze_it_in_both_modes(self, tmp_path, monkeypatch):
        # Arrange
        monkeypatch.setenv(runs.RUNS_DIRECTORY_ENV, str(tmp_path))

        # Act
        app = design_and_launch(open_page(NEW_STUDY))
        [launched] = study.list_studies(tmp_path)
        wait_until(lambda: not study.state(launched).active, timeout=240)
        analysis = open_page(STUDIES)
        pivot_tabs = [tab.label for tab in analysis.tabs]
        next(item for item in analysis.radio if item.label == "Compare").set_value("all").run()

        # Assert
        assert not app.exception and not analysis.exception
        assert launched.title == "Three algorithms" and launched.design.task_count == 18
        assert len(study.runs_table(launched)) == 18
        assert pivot_tabs == [
            "Verdict",
            "Wilcoxon and A12",
            "Ranking",
            "Distributions",
            "Fronts",
            "Runs",
        ]
        assert any("Friedman's test" in block.value for block in analysis.markdown)

    def test_should_say_there_is_no_study_yet(self, tmp_path, monkeypatch):
        # Arrange
        monkeypatch.setenv(runs.RUNS_DIRECTORY_ENV, str(tmp_path))

        # Act
        app = open_page(STUDIES)

        # Assert
        assert not app.exception
        assert any("There is no study yet" in info.value for info in app.info)
