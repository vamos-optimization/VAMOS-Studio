"""The configuration form of an algorithm, shared by New run and New study.

The form is built from the algorithm's grammar (vamos_studio/configuration_form.py): one widget per
active parameter, a button that resets it, and the configuration as a command line. Its widgets are
keyed by a prefix, so that a page can hold several forms (New study, one per contender) and keep
each one's values across reruns. For NSGA-III and RVEA a second control chooses where their
reference vectors come from (vamos_studio/backend/vector_files.py).
"""

from __future__ import annotations

import streamlit as st

from vamos_studio.backend import vector_files
from vamos_studio.backend.upstream.parameter_space import Parameter, ParameterSpace
from vamos_studio.configuration_form import active_fields, changes, configuration_of
from vamos_studio.parameter_tree import format_value

PREFIX = "new_run"


def widget_key(space: ParameterSpace, name: str, prefix: str = PREFIX) -> str:
    """The key of the widget of parameter `name`, under `prefix` (one form per prefix)."""
    return f"{prefix}.{space.name}.{name}"


def current_values(space: ParameterSpace, prefix: str = PREFIX) -> dict[str, object]:
    """The form's value of every parameter: what the user set, or the default."""
    return {
        parameter.name: st.session_state.get(
            widget_key(space, parameter.name, prefix), parameter.default
        )
        for parameter in space.all_parameters()
    }


def reset_to_default(space: ParameterSpace, prefix: str = PREFIX) -> None:
    """Put every parameter of the form back to its default."""
    for parameter in space.all_parameters():
        st.session_state[widget_key(space, parameter.name, prefix)] = parameter.default


def render_parameter(
    space: ParameterSpace, parameter: Parameter, depth: int, prefix: str = PREFIX
) -> None:
    """The widget of one parameter, indented by its depth in the tree."""
    key = widget_key(space, parameter.name, prefix)
    st.session_state.setdefault(key, parameter.default)
    label = ("↳ " * depth) + parameter.display_name
    help_text = f"`{parameter.name}`. {parameter.description}"
    if parameter.type == "categorical":
        st.selectbox(label, parameter.values, key=key, format_func=format_value, help=help_text)
    elif parameter.type == "boolean":
        st.checkbox(label, key=key, help=help_text)
    elif parameter.type == "int":
        st.number_input(
            label,
            min_value=int(parameter.low),
            max_value=int(parameter.high),
            step=1,
            key=key,
            help=help_text,
        )
    else:
        st.number_input(
            label,
            min_value=float(parameter.low),
            max_value=float(parameter.high),
            step=(parameter.high - parameter.low) / 100,
            format="%g",
            key=key,
            help=help_text,
        )


def render_configuration(space: ParameterSpace, prefix: str = PREFIX):
    """The configuration form; returns the configuration it describes."""
    st.button(
        "Reset to the default configuration",
        on_click=reset_to_default,
        args=(space, prefix),
        key=f"{prefix}.{space.name}.reset",
        icon=":material/restart_alt:",
    )
    fields = active_fields(space, current_values(space, prefix))
    columns = st.columns(2)
    for index, field in enumerate(fields):
        with columns[index % 2]:
            render_parameter(space, field.parameter, field.depth, prefix)
    configuration = configuration_of(space, current_values(space, prefix))
    changed = changes(configuration)
    if changed:
        st.caption(
            "Changed from the default: "
            + ", ".join(
                f"`{c.name}` {format_value(c.default)} → {format_value(c.value)}" for c in changed
            )
        )
    else:
        st.caption("This is the default configuration.")
    st.code(configuration.to_cli(), language="bash", wrap_lines=True)
    return configuration


LATTICE = "lattice"
VECTOR_OPTIONS = {
    LATTICE: "Das-Dennis lattice (VAMOS's default)",
    vector_files.PACKAGED: "A weight vector file shipped with VAMOS",
    vector_files.USER_FILE: "Your own file",
}


def render_reference_vectors(algorithm: str, n_obj: int, prefix: str = PREFIX) -> dict | None:
    """Where NSGA-III and RVEA take their reference vectors from; None for VAMOS's lattice."""
    label = "NSGA-III" if algorithm == "nsgaiii" else "RVEA"
    shipped = vector_files.packaged_files(n_obj)
    options = [LATTICE, vector_files.USER_FILE]
    if shipped:
        options.insert(1, vector_files.PACKAGED)
    choice = st.radio(
        "Reference vectors",
        options,
        format_func=VECTOR_OPTIONS.get,
        horizontal=True,
        key=f"{prefix}.vectors.{algorithm}.{n_obj}",
        help=f"{label} builds its reference vectors as a Das-Dennis lattice. As in jMetal and "
        "Evolver, it can start from a file of weight vectors instead: one of jMetal's files that "
        "VAMOS ships, or your own. With a file, the population is its number of vectors.",
    )
    if choice == LATTICE:
        return None
    if choice == vector_files.PACKAGED:
        name = st.selectbox(
            f"File for {n_obj} objectives",
            shipped,
            key=f"{prefix}.vectors.file.{n_obj}",
            help="jMetal's weight vector files, named W<objectives>D_<vectors>.dat.",
        )
        return vector_files.packaged(name)
    upload = st.file_uploader(
        f"A file of weight vectors with {n_obj} components each",
        type=["dat", "csv", "txt"],
        key=f"{prefix}.vectors.upload.{algorithm}.{n_obj}",
        help="One vector per line, its components separated by spaces or commas; each vector "
        "non-negative and summing to 1.",
    )
    if upload is None:
        st.info("Choose a file to launch the run with it.", icon=":material/upload_file:")
        return {}
    try:
        return vector_files.uploaded(upload.name, upload.getvalue(), n_obj)
    except ValueError as error:
        st.error(f"{upload.name} cannot be used: {error}")
        return {}
