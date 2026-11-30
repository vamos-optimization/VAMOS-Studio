"""New study: compare contenders on several problems, with many independent runs of each.

The idea is Validation's in Evolver-Studio (app_pages/validation.py): choose the problems, the
contenders (algorithms with their default configuration or another one) and the budget, and launch
the study in the background. Every contender runs on every problem with the same seeds and budget;
Compare › Study analysis compares them (vamos_studio/backend/study.py).
"""

import os

import streamlit as st

from vamos_studio.backend import approximate_fronts, runs, study
from vamos_studio.backend.catalogue import (
    algorithm_entries,
    problem_details,
    problem_entries,
    reference_front,
)
from vamos_studio.backend.indicators import APPROXIMATE, EXACT, HV_METHODS
from vamos_studio.backend.upstream.vamos_bridge import builtin_space
from vamos_studio.on_demand import default_method
from vamos_studio.run_form import render_configuration, render_reference_vectors

CONTENDERS_KEY = "new_study.contenders"
SELECTED_STUDY = "selected_study"
STUDIES_PAGE = "pages/studies.py"
DEFAULT_RUNS = 10
DEFAULT_EVALUATIONS = 25000
DEFAULT_POPULATION = 100
DEFAULT_PARALLEL = max(1, (os.cpu_count() or 2) // 2)


def problem_label(entry, n_obj: int | None) -> str:
    return entry.label if n_obj is None else f"{entry.label} ({n_obj} objectives)"


def reference_choice(entry, n_obj: int | None) -> str | None:
    """What a problem is measured against: its exact front, else its approximate one, else None."""
    objectives = n_obj or entry.n_obj
    if reference_front(entry.key, objectives) is not None:
        return "exact"
    details = problem_details(entry.key, objectives)
    front_arguments = approximate_fronts.front_arguments(entry.key, details.n_var, objectives, {})
    if approximate_fronts.load(runs.runs_directory(), entry.key, front_arguments) is not None:
        return "approximate"
    return None


def render_problems() -> tuple[list[study.StudyProblem], str | None]:
    """Section 1: the problems, all of one encoding, with their numbers of objectives."""
    st.subheader("1. Problems")
    entries = {entry.label: entry for entry in problem_entries() if entry.available}
    chosen = st.multiselect(
        "Problems",
        list(entries),
        key="new_study.problems",
        help="Every contender runs on every problem. They must all have the same encoding.",
    )
    problems, encodings, missing = [], set(), []
    for label in chosen:
        entry = entries[label]
        encodings.add(entry.encoding)
        n_obj = None
        if len(entry.n_obj_options) > 1:
            n_obj = st.selectbox(
                f"Objectives of {entry.label}",
                entry.n_obj_options,
                index=entry.n_obj_options.index(entry.n_obj),
                key=f"new_study.n_obj.{entry.key}",
            )
        front = reference_choice(entry, n_obj)
        if front is None:
            missing.append(problem_label(entry, n_obj))
            continue
        problems.append(
            study.StudyProblem(entry.key, problem_label(entry, n_obj), n_obj, None, {}, front)
        )
    if missing:
        st.warning(
            "No reference front, so no indicator could measure the runs of: "
            + ", ".join(missing)
            + ". Build an approximate front for them first (Explore › Problems, or runs added "
            "to it from New run)."
        )
    if len(encodings) > 1:
        st.error("The problems of a study must all have the same encoding.")
        return problems, None
    return problems, next(iter(encodings), None)


def render_contender_form(encoding: str, problems: list[study.StudyProblem]) -> None:
    """The form that adds a contender: an algorithm, its name, and maybe another configuration."""
    algorithms = [entry for entry in algorithm_entries() if encoding in entry.encodings]
    left, right = st.columns(2)
    algorithm = left.selectbox(
        "Algorithm", algorithms, format_func=lambda item: item.label, key="new_study.algorithm"
    )
    name = right.text_input(
        "Name", value=algorithm.label, key=f"new_study.name.{algorithm.key}"
    ).strip()
    space = builtin_space(algorithm.key, encoding)
    custom = st.checkbox(
        "Change its configuration",
        key=f"new_study.custom.{algorithm.key}",
        help="Without it, the contender runs the algorithm's default configuration.",
    )
    prefix = f"new_study.form.{algorithm.key}"
    values = dict(space.default_configuration().values)
    vectors = None
    if custom:
        values = dict(render_configuration(space, prefix).values)
        n_objs = {problem.n_obj for problem in problems}
        if len(n_objs) == 1 and algorithm.key in ("nsgaiii", "rvea") and problems:
            objectives = next(iter(n_objs)) or 2
            vectors = render_reference_vectors(algorithm.key, objectives, prefix) or None
    names = [item.name for item in st.session_state.get(CONTENDERS_KEY, [])]
    if st.button(
        "Add the contender",
        icon=":material/add:",
        disabled=not name or name in names,
        help="Each contender needs a name of its own." if name in names else None,
    ):
        st.session_state.setdefault(CONTENDERS_KEY, []).append(
            study.Contender(name, algorithm.key, values, vectors)
        )
        st.rerun()


def render_contenders(encoding: str | None, problems: list[study.StudyProblem]):
    """Section 2: the contenders added so far, and the form that adds one."""
    st.subheader("2. Contenders")
    contenders = [
        item
        for item in st.session_state.get(CONTENDERS_KEY, [])
        if encoding is None or builtin_space(item.algorithm, encoding) is not None
    ]
    for index, item in enumerate(contenders):
        what, action = st.columns([6, 1], vertical_alignment="center")
        space = builtin_space(item.algorithm, encoding) if encoding else None
        changed = space is not None and dict(space.default_configuration().values) != dict(
            item.configuration
        )
        what.markdown(
            f"**{item.name}** · {item.algorithm}"
            + (" · another configuration" if changed else " · default configuration")
            + (" · reference vectors from a file" if item.reference_vectors else "")
        )
        if action.button("", key=f"new_study.remove.{index}", icon=":material/delete:"):
            st.session_state[CONTENDERS_KEY].remove(item)
            st.rerun()
    if encoding is None:
        st.info("Choose the problems first: the contenders depend on their encoding.")
        return contenders
    with st.expander("Add a contender", expanded=len(contenders) < 2):
        render_contender_form(encoding, problems)
    return contenders


def render_budget(problems: list[study.StudyProblem]) -> dict:
    """Section 3: what every contender runs with."""
    st.subheader("3. Budget")
    columns = st.columns(4)
    evaluations = columns[0].number_input(
        "Evaluations per run", 100, 10_000_000, DEFAULT_EVALUATIONS, step=1000
    )
    count = columns[1].number_input(
        "Independent runs",
        study.MIN_RUNS,
        1000,
        DEFAULT_RUNS,
        help="Per contender and problem. Run i uses the first seed + i, the same for every "
        "contender.",
    )
    seed = columns[2].number_input("First seed", 0, 2**31 - 1, 1)
    parallel = columns[3].number_input(
        "Runs in parallel", 1, max(1, os.cpu_count() or 1), DEFAULT_PARALLEL
    )
    left, right = st.columns(2)
    common = left.checkbox(
        "The same population size for every contender",
        value=True,
        help="As in Evolver-Studio's Validation. Without it, each contender keeps its own.",
    )
    pop_size = left.number_input(
        "Population size", 20, 200, DEFAULT_POPULATION, disabled=not common
    )
    most = max((problem.n_obj or 2 for problem in problems), default=2)
    hv = right.radio(
        "Hypervolume",
        list(HV_METHODS),
        index=list(HV_METHODS).index(default_method(most)),
        format_func=HV_METHODS.get,
        horizontal=True,
        help="How HV and NHV are computed for every run as it ends: exactly, or by VAMOS's "
        "approximation, much faster with many objectives.",
    )
    return {
        "max_evaluations": int(evaluations),
        "runs": int(count),
        "seed": int(seed),
        "parallel": int(parallel),
        "pop_size": int(pop_size) if common else None,
        "hv": hv if hv in (EXACT, APPROXIMATE) else EXACT,
    }


st.title("New study")
st.markdown(
    "Compare algorithms, or configurations of one, on several problems: every contender runs on "
    "every problem with the same budget and seeds, many times, and **Compare › Study analysis** "
    "says which is better, where and by how much."
)

problems, encoding = render_problems()
contenders = render_contenders(encoding, problems)
budget = render_budget(problems)

st.subheader("4. Launch")
title = st.text_input("Name of the study", placeholder="e.g. NSGA-II against MOEA/D")
design = study.StudyDesign(
    problems=tuple(problems), contenders=tuple(contenders), encoding=encoding or "real", **budget
)
found = study.validate(design) if encoding else ["Choose the problems."]
st.caption(
    f"{len(contenders)} contenders × {len(problems)} problems × {budget['runs']} runs = "
    f"**{design.task_count:,} runs**, {design.total_evaluations:,} evaluations in all."
)
for text in found:
    st.caption(f":material/error: {text}")
if st.button(
    "Launch the study", type="primary", icon=":material/play_arrow:", disabled=bool(found)
):
    launched = study.launch(design, runs.runs_directory(), title=title.strip())
    st.session_state[SELECTED_STUDY] = launched.study_id
    st.session_state[CONTENDERS_KEY] = []
    st.switch_page(STUDIES_PAGE)
