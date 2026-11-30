"""Comparative studies: contenders run many times on the same problems, to be compared.

A study has **contenders**, each an algorithm with a configuration of its grammar (its default one
or another) and a name, and **problems**, each with its arguments and the reference front it is
measured against. Every contender runs on every problem with the same evaluation budget, the same
seeds (`seed` to `seed + runs - 1`) and, by default, the same population size, as independent runs.
That is the idea of Validation in Evolver-Studio (evolver_studio/validation.py); VAMOS's own
studies (`vamos.create_study`) run their tasks one at a time and take one population and one
number of objectives for every problem, so the studio runs its studies itself, as series.

A detached process (`python -m vamos_studio.backend.study <study-dir>`) launches the runs, at most
`parallel` at a time (`series.drive_jobs`), and measures each one as it ends with the quality
indicators (`indicators.compute_all`), into `indicators.csv`, so that the analysis computes nothing.
Everything about a study is in `<runs directory>/studies/<study-id>/`: what it asks for
(`study.json`), the PID and log of that process, the marks that cancel or stop it, the snapshots of
the approximate fronts it is measured with, and the indicators. Each run is an ordinary run,
`<study-id>_c<contender>_p<problem>_seed_<seed>`, so it opens in History and Results as any other.
"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Final

import pandas as pd

from . import approximate_fronts, runs, series, vector_files
from .indicators import APPROXIMATE, EXACT, available_indicators, compute_all
from .runs import RunState, SolveRequest
from .series import SeriesState
from .upstream.vamos_bridge import builtin_space

STUDIES_DIRECTORY: Final = "studies"
STUDY_FILE: Final = "study.json"
INDICATORS_FILE: Final = "indicators.csv"
FRONTS_DIRECTORY: Final = "fronts"
PID_FILE: Final = series.PID_FILE
LOG_FILE: Final = series.LOG_FILE
CANCELLED_FILE: Final = series.CANCELLED_FILE
STOP_FILE: Final = series.STOP_FILE
MIN_RUNS: Final = 2
# The reference fronts a study can measure with: it needs one for every problem.
REFERENCE_FRONTS: Final = ("exact", "approximate")


@dataclass(slots=True, frozen=True)
class StudyProblem:
    """A problem of a study.

    Attributes:
        key: The VAMOS problem id (e.g. "dtlz2").
        label: Its name in the study (e.g. "DTLZ2 (3 objectives)"), distinct from the others'.
        n_obj: Its number of objectives, for a problem that lets you choose; None for its default.
        n_var: Its number of variables; None for its default.
        problem_kwargs: Its other arguments, by name.
        reference_front: What its runs are measured against: "exact" or "approximate".
    """

    key: str
    label: str
    n_obj: int | None = None
    n_var: int | None = None
    problem_kwargs: dict[str, Any] = field(default_factory=dict)
    reference_front: str = "exact"


@dataclass(slots=True, frozen=True)
class Contender:
    """An algorithm with a configuration, compared in a study.

    Attributes:
        name: Its name in the study, distinct from the others'.
        algorithm: The VAMOS algorithm id (e.g. "nsgaii").
        configuration: The values of its grammar's active parameters.
        reference_vectors: For NSGA-III and RVEA, the file of reference vectors they start from
            (see `vector_files`); None for the lattice.
    """

    name: str
    algorithm: str
    configuration: dict[str, Any]
    reference_vectors: dict[str, Any] | None = None


@dataclass(slots=True, frozen=True)
class StudyDesign:
    """What a study compares, and how.

    Attributes:
        problems: The problems, all of one encoding.
        contenders: The contenders.
        encoding: The problems' encoding, which every contender's grammar is for.
        max_evaluations: The evaluation budget of every run.
        runs: How many independent runs of each contender on each problem.
        seed: The seed of the first run; run i uses `seed + i`, the same for every contender.
        pop_size: The population size of every contender, or None to keep each one's own.
        parallel: How many runs may be active at a time.
        hv: How the hypervolume is computed: `EXACT` or `APPROXIMATE`.
    """

    problems: tuple[StudyProblem, ...]
    contenders: tuple[Contender, ...]
    encoding: str
    max_evaluations: int = 25000
    runs: int = 10
    seed: int = 1
    pop_size: int | None = 100
    parallel: int = 4
    hv: str = EXACT

    @property
    def seeds(self) -> range:
        return range(self.seed, self.seed + self.runs)

    @property
    def task_count(self) -> int:
        """How many runs the study makes."""
        return len(self.problems) * len(self.contenders) * self.runs

    @property
    def total_evaluations(self) -> int:
        """The evaluations of all its runs together."""
        return self.task_count * self.max_evaluations

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, values: dict[str, Any]) -> StudyDesign:
        values = dict(values)
        values["problems"] = tuple(StudyProblem(**item) for item in values["problems"])
        values["contenders"] = tuple(Contender(**item) for item in values["contenders"])
        return cls(**values)


@dataclass(slots=True, frozen=True)
class Study:
    """A study, as kept on disk.

    Attributes:
        directory: Where its files are; its name is the study's identifier.
        design: What it compares, and how.
        title: Its name, given by the user.
    """

    directory: Path
    design: StudyDesign
    title: str = ""

    @property
    def study_id(self) -> str:
        return self.directory.name

    @property
    def runs_directory(self) -> Path:
        return self.directory.parent.parent

    @property
    def label(self) -> str:
        return f"{self.title} ({self.study_id})" if self.title else self.study_id

    def run_id(self, contender: int, problem: int, seed: int) -> str:
        return f"{self.study_id}_c{contender}_p{problem}_seed_{seed}"

    def run(self, contender: int, problem: int, seed: int) -> runs.SolveRun:
        return runs.SolveRun(self.runs_directory / self.run_id(contender, problem, seed))


@dataclass(slots=True, frozen=True)
class Task:
    """A run of a study, which may not have started.

    Attributes:
        contender: The contender's name.
        problem: The problem's label.
        seed: Its random seed.
        run: The run.
        state: The value of its run's state, or "queued", "not started" or "deleted".
    """

    contender: str
    problem: str
    seed: int
    run: runs.SolveRun
    state: str


def validate(design: StudyDesign) -> list[str]:
    """What is wrong with a study's design; empty when it is fine."""
    return _budget_problems(design) + _naming_problems(design) + _contender_problems(design)


def _budget_problems(design: StudyDesign) -> list[str]:
    found = []
    if not design.problems:
        found.append("Choose at least one problem.")
    if len(design.contenders) < 2:
        found.append("A study compares at least two contenders.")
    if design.runs < MIN_RUNS:
        found.append(f"A study needs at least {MIN_RUNS} runs of each contender on each problem.")
    if design.parallel < 1:
        found.append("At least one run must be active at a time.")
    if design.seed + design.runs - 1 > series.MAX_SEED:
        found.append(f"The seeds of the study must not exceed {series.MAX_SEED}.")
    if design.hv not in (EXACT, APPROXIMATE):
        found.append(f"Unknown hypervolume method '{design.hv}'.")
    return found


def _naming_problems(design: StudyDesign) -> list[str]:
    found = []
    for names, what in (
        ([c.name for c in design.contenders], "contenders"),
        ([p.label for p in design.problems], "problems"),
    ):
        if len(set(names)) != len(names):
            found.append(f"The {what} need distinct names.")
    for problem in design.problems:
        if problem.reference_front not in REFERENCE_FRONTS:
            found.append(f"{problem.label} needs a reference front to be measured against.")
    return found


def _contender_problems(design: StudyDesign) -> list[str]:
    found = []
    n_objs = {problem.n_obj for problem in design.problems}
    for contender in design.contenders:
        if builtin_space(contender.algorithm, design.encoding) is None:
            found.append(f"{contender.name} cannot solve {design.encoding} problems.")
        if contender.reference_vectors is None:
            continue
        if not vector_files.takes_vectors(contender.algorithm):
            found.append(f"{contender.name} does not take a file of reference vectors.")
        if len(n_objs) != 1:
            found.append(
                f"{contender.name} starts from a file of reference vectors: every problem needs "
                "the same number of objectives."
            )
    return found


def request_of(
    design: StudyDesign, contender: Contender, problem: StudyProblem, seed: int
) -> SolveRequest:
    """The request of the run of `contender` on `problem` with `seed`."""
    space = builtin_space(contender.algorithm, design.encoding)
    if space is None:
        raise ValueError(f"{contender.name} cannot solve {design.encoding} problems.")
    values = dict(contender.configuration)
    if design.pop_size is not None and "pop_size" in values:
        values["pop_size"] = design.pop_size
    configuration = space.configuration(values, complete=True)
    return SolveRequest(
        problem=problem.key,
        algorithm=contender.algorithm,
        encoding=design.encoding,
        space=space.name,
        space_hash=space.content_hash(),
        configuration=dict(configuration.values),
        max_evaluations=design.max_evaluations,
        seed=seed,
        n_obj=problem.n_obj,
        n_var=problem.n_var,
        problem_kwargs=dict(problem.problem_kwargs),
        reference_front=problem.reference_front,
        reference_vectors=contender.reference_vectors,
    )


def launch(design: StudyDesign, parent: Path, title: str = "") -> Study:
    """Start a study in the background.

    Raises:
        ValueError: If the design is not valid, or a problem is measured against an approximate
            front that does not exist.
    """
    problems = validate(design)
    if problems:
        raise ValueError(" ".join(problems))
    for contender in design.contenders:  # every configuration builds, before anything is written
        for problem in design.problems:
            request_of(design, contender, problem, design.seed)
    directory = runs.new_run_directory(parent / STUDIES_DIRECTORY)
    directory.mkdir(parents=True)
    for index, problem in enumerate(design.problems):
        if problem.reference_front != "approximate":
            continue
        arguments = runs.run_arguments(
            request_of(design, design.contenders[0], problem, design.seed)
        )
        front = approximate_fronts.load(parent, problem.key, arguments)
        if front is None:
            raise ValueError(f"There is no approximate front of {problem.label} to measure with.")
        snapshot = directory / FRONTS_DIRECTORY / f"p{index}"
        snapshot.mkdir(parents=True)
        approximate_fronts.snapshot(front, snapshot)
    runs.write_json(directory / STUDY_FILE, {"title": title, "design": design.to_dict()})
    with (directory / LOG_FILE).open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "vamos_studio.backend.study", str(directory)],
            cwd=directory,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    (directory / PID_FILE).write_text(f"{process.pid}\n", encoding="utf-8")
    threading.Thread(target=process.wait, daemon=True).start()
    return load(directory)


def load(directory: Path) -> Study:
    """The study in `directory`."""
    saved = json.loads((directory / STUDY_FILE).read_text(encoding="utf-8"))
    return Study(directory, StudyDesign.from_dict(saved["design"]), saved.get("title", ""))


def list_studies(parent: Path) -> list[Study]:
    """The studies under runs dir `parent`, newest first."""
    root = parent / STUDIES_DIRECTORY
    if not root.is_dir():
        return []
    return [load(path.parent) for path in sorted(root.glob(f"*/{STUDY_FILE}"), reverse=True)]


def tasks(study: Study) -> list[Task]:
    """The runs of a study with their states, contender by contender and problem by problem."""
    launching = _is_active(study) and not _is_cancelled(study) and not _is_stop_requested(study)
    design = study.design
    found = []
    for c, contender in enumerate(design.contenders):
        for p, problem in enumerate(design.problems):
            for seed in design.seeds:
                run = study.run(c, p, seed)
                if (run.directory / runs.REQUEST_FILE).is_file():
                    value = runs.state(run).value
                elif (study.directory / f"started_{study.run_id(c, p, seed)}").is_file():
                    value = series.DELETED
                else:
                    value = series.QUEUED if launching else series.NOT_STARTED
                found.append(Task(contender.name, problem.label, seed, run, value))
    return found


def state(study: Study) -> SeriesState:
    """The state of a study: its process, or else what became of its runs."""
    values = [task.state for task in tasks(study)]
    if _is_active(study) or any(
        v in (RunState.RUNNING.value, RunState.STARTING.value) for v in values
    ):
        return SeriesState.RUNNING
    if _is_cancelled(study):
        return SeriesState.CANCELLED
    if _is_stop_requested(study):
        return SeriesState.STOPPED_BY_USER
    if series.NOT_STARTED in values:
        return SeriesState.STOPPED
    if all(v == RunState.FINISHED.value for v in values):
        return SeriesState.FINISHED
    return SeriesState.FINISHED_WITH_PROBLEMS


def progress(study: Study) -> tuple[int, int]:
    """How many of the study's runs have ended, and how many it has."""
    ended = sum(
        task.state
        in (
            RunState.FINISHED.value,
            RunState.STOPPED.value,
            RunState.FAILED.value,
            RunState.CANCELLED.value,
        )
        for task in tasks(study)
    )
    return ended, study.design.task_count


def cancel(study: Study) -> None:
    """Launch no more runs, and cancel the active ones."""
    (study.directory / CANCELLED_FILE).write_text("cancelled by the user\n", encoding="utf-8")
    for task in tasks(study):
        if task.state in (RunState.RUNNING.value, RunState.STARTING.value):
            runs.cancel(task.run)


def measure(study: Study, run: runs.SolveRun) -> dict[str, float] | None:
    """The quality indicators of a run of the study, as the study computes them; None without.

    A run without results (failed, cancelled) has none.
    """
    if not runs.state(run).has_results:
        return None
    reference, _ = runs.reference_front_of(run)
    front = runs.result_front(run)[0]
    if reference is None or front is None or not len(front):
        return None
    return compute_all(front, reference, study.design.hv)


def record(study: Study, run: runs.SolveRun) -> None:
    """Measure a run that has ended, and add its values to the study's `indicators.csv`."""
    values = measure(study, run)
    if values is None:
        return
    path = study.directory / INDICATORS_FILE
    keys = [entry.key for entry in available_indicators()]
    new = not path.is_file()
    with path.open("a", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        if new:
            writer.writerow(["run_id", *keys])
        writer.writerow([run.run_id, *(repr(float(values[key])) for key in keys)])


def runs_table(study: Study) -> pd.DataFrame:
    """Every run of the study with results: one row each, with its indicators.

    The columns are `contender`, `problem`, `seed`, `run_id`, `seconds` and one per indicator (by
    its key: "hv", "igd_plus", ...). Runs that ended with results but were not measured (the
    study's process stopped first) are measured now, and recorded.
    """
    path = study.directory / INDICATORS_FILE
    measured = (
        pd.read_csv(path).drop_duplicates("run_id", keep="last").set_index("run_id")
        if path.is_file()
        else pd.DataFrame()
    )
    rows = []
    for task in tasks(study):
        if task.state not in (RunState.FINISHED.value, RunState.STOPPED.value):
            continue
        run_id = task.run.run_id
        if run_id in measured.index:
            values = measured.loc[run_id].to_dict()
        else:
            values = measure(study, task.run)
            if values is None:
                continue
            record(study, task.run)
        status = runs.read_status(task.run)
        seconds = (
            status.elapsed_seconds - status.paused_seconds if status is not None else float("nan")
        )
        rows.append(
            {
                "contender": task.contender,
                "problem": task.problem,
                "seed": task.seed,
                "run_id": run_id,
                "seconds": seconds,
                **{key: float(value) for key, value in values.items()},
            }
        )
    columns = ["contender", "problem", "seed", "run_id", "seconds"] + [
        entry.key for entry in available_indicators()
    ]
    return pd.DataFrame(rows, columns=columns)


def drive(study: Study, poll_seconds: float = series.POLL_SECONDS) -> None:
    """Launch the runs of a study, and measure each one as it ends, until none is left."""
    design = study.design
    jobs = []
    for seed in design.seeds:  # seed by seed, so that a partial study is balanced
        for p, problem in enumerate(design.problems):
            snapshot = (
                study.directory / FRONTS_DIRECTORY / f"p{p}"
                if problem.reference_front == "approximate"
                else None
            )
            for c, contender in enumerate(design.contenders):
                jobs.append(
                    series.Job(
                        study.run_id(c, p, seed),
                        request_of(design, contender, problem, seed),
                        snapshot,
                    )
                )
    series.drive_jobs(
        jobs,
        study.runs_directory,
        design.parallel,
        lambda: _is_cancelled(study) or _is_stop_requested(study),
        lambda job: (study.directory / f"started_{job.name}").touch(),
        lambda run: record(study, run),
        poll_seconds,
    )


def _is_active(study: Study) -> bool:
    try:
        pid = int((study.directory / PID_FILE).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    return runs.is_alive(pid)


def _is_cancelled(study: Study) -> bool:
    return (study.directory / CANCELLED_FILE).is_file()


def _is_stop_requested(study: Study) -> bool:
    return (study.directory / STOP_FILE).is_file()


def main(arguments: list[str]) -> int:
    """Entry point: `python -m vamos_studio.backend.study <study-dir>`."""
    if len(arguments) != 1:
        print("usage: python -m vamos_studio.backend.study <study-dir>", file=sys.stderr)
        return 2
    drive(load(Path(arguments[0])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))


__all__ = [
    "Contender",
    "Study",
    "StudyDesign",
    "StudyProblem",
    "Task",
    "cancel",
    "launch",
    "list_studies",
    "load",
    "progress",
    "request_of",
    "runs_table",
    "state",
    "tasks",
    "validate",
]
