"""The runs of a comparative study as the CSV file SAES 2 reads.

SAES (https://github.com/saes-suite/saes) analyzes the results of an experimental study from one
CSV file with six columns: `algorithm`, `instance`, `metric`, `run_id`, `value` and `maximize`
(whether higher values of the metric are better), one row per run, problem and indicator. The
study's runs are written in that format, so that SAES can analyze them as any other study, with the
analyses the studio does not make (Bayesian tests, other post-hoc procedures, TOST...). SAES is not
needed to write it: the format was checked with SAES 2.1.1's own validator.

SAES 1 read two files with other columns; Evolver-Studio and VAMOS's Studio Panel still write those.

Nothing here depends on Streamlit.
"""

from __future__ import annotations

from typing import Final

import pandas as pd

from vamos_studio.backend.indicators import indicator
from vamos_studio.study_stats import indicator_keys

COLUMNS: Final = ("algorithm", "instance", "metric", "run_id", "value", "maximize")


def saes_table(runs: pd.DataFrame) -> pd.DataFrame:
    """The runs of a study as SAES 2's table: one row per run and indicator.

    Args:
        runs: The runs table of the study (`backend.study.runs_table`).

    Returns:
        The table, with the columns `COLUMNS`; the metric is the indicator's short name, and the
        run is its seed, the same for every contender.
    """
    rows = []
    for key in indicator_keys(runs):
        entry = indicator(key)
        for row in runs.dropna(subset=[key]).itertuples():
            rows.append(
                {
                    "algorithm": row.contender,
                    "instance": row.problem,
                    "metric": entry.short_name,
                    "run_id": int(row.seed),
                    "value": float(getattr(row, key)),
                    "maximize": bool(entry.maximized),
                }
            )
    return pd.DataFrame(rows, columns=list(COLUMNS))


def saes_csv(runs: pd.DataFrame) -> str:
    """The runs of a study as the text of SAES 2's CSV file."""
    return saes_table(runs).to_csv(index=False)
