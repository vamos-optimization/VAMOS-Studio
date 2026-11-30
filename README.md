# VAMOS-Studio

A graphical front end and analysis tool for [VAMOS](https://github.com/vamos-optimization/VAMOS),
a Python framework for multi-objective optimization. It is inspired by
[Evolver-Studio](https://github.com/jMetal/Evolver), with VAMOS as its backend.

> **Status:** first prototype (0.1.0.dev0): NSGA-II on the real-coded ZDT and DTLZ problems (DTLZ
> with two or three objectives, drawn in 3D). The other algorithms, encodings and problems are
> listed in the app as coming soon.

## What it does

| Section | Page | |
| --- | --- | --- |
| **Explore** | **Algorithms** | The parameter space of each algorithm as a grammar: tree, table, default configuration and YAML |
| | **Problems** | The problem families, with each problem's arguments, bounds, reference front (in 3D for three objectives) and the approximate fronts built from runs |
| | **Quality indicators** | What each indicator measures, with a sandbox to see how they respond |
| **Solve** | **New run** | Choose a problem and set its arguments, choose an algorithm and adjust its configuration, set the budget and launch one run or a series of independent runs |
| | **Monitor** | Follow a run or a series live, with the fronts as they converge; stop it keeping its results, or cancel it |
| | **History** | Every run with its state; open one in the monitor or the results |
| | **Results** | The front with its knee and extremes, the quality indicators, the solutions and the details of the run; for a series of independent runs, their fronts and union and their quality indicators with summary statistics, or any of its runs |
| **Compare** | **New study** | Compare algorithms, or configurations of one, on several problems: the same budget and seeds for every contender, many independent runs, in the background |
| | **Study analysis** | The analysis of a study: Wilcoxon tests and A12 against a pivot or all against all, the ranking over the problems with Demšar's critical difference plot, boxplots and fronts; tables in LaTeX and the runs for SAES |
| **Learn** | **Tutorials** | Interactive tutorials by level (S1–S4 basic so far): runs launched from the tutorial with the values to expect, and Jupyter notebooks that do the same with VAMOS's Python API |

Runs go on in the background and are kept in `solve-runs/` (set `VAMOS_STUDIO_RUNS` to use another
directory), each with VAMOS's run artifact. For problems without a known reference front, runs can
build an approximate one, kept in `solve-runs/reference-fronts/`. Fronts are measured against jMetal's reference fronts,
the same files Evolver-Studio uses, so the values of both tools match.

## Quick start

VAMOS-Studio needs Python 3.11 or newer. With Conda:

```bash
make env   # creates (or updates) the vamos-studio Conda environment
make run   # opens the app in the browser
```

Or with any virtual environment:

```bash
python -m pip install -e ".[dev]"
streamlit run app.py
```

Install the `fast` extra (`pip install -e ".[fast]"`) for VAMOS's Numba kernels.

## Development

```bash
make test    # pytest
make lint    # ruff check and format check
make format  # ruff format
```

See [CLAUDE.md](CLAUDE.md) for the architecture, [CODING_GUIDELINES.md](CODING_GUIDELINES.md)
and [GIT_GUIDELINES.md](GIT_GUIDELINES.md).

## License

VAMOS-Studio is distributed under the [MIT license](LICENSE).
