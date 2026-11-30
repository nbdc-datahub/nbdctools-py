from __future__ import annotations

import collections
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import polars as pl

from .exceptions import NBDCtoolsRError


_VALID_RETURN_MODES = frozenset(("polars_sink", "pd", "pd_sink", "polars"))
_PANDAS_MODES = frozenset(("pd", "pd_sink"))

# Rscript runs this with three paths: the arguments as JSON, the Arrow file to
# write the dataset to, and the file to write the message of an R error to.
_R_SCRIPT = """\
paths <- commandArgs(trailingOnly = TRUE)
tryCatch(
  {
    loadNamespace("NBDCtools")
    kwargs <- jsonlite::fromJSON(paths[1])
    # An empty Python list arrives as an empty R list. Pass it on as the empty
    # character vector it stands for.
    kwargs <- lapply(kwargs, function(value) if (is.list(value) && length(value) == 0) character(0) else value)
    dataset <- do.call(NBDCtools::create_dataset, kwargs)
    arrow::write_feather(dataset, sink = paths[2])
  },
  error = function(err) {
    writeLines(conditionMessage(err), paths[3])
    quit(save = "no", status = 1)
  }
)
"""


def _json_default(value: Any) -> str:
    if isinstance(value, os.PathLike):
        return os.fspath(value)
    raise TypeError(
        f"create_dataset cannot pass a value of type {type(value).__name__} to R. "
        "Use text, numbers, booleans, None, lists or dicts."
    )


def create_dataset(
    dir_data: str | Path,
    study: str,
    *,
    return_mode: str = "polars_sink",
    **kwargs: Any,
) -> Any:
    """Build a dataset with ``NBDCtools::create_dataset`` in R.

    Every call starts R, runs ``NBDCtools::create_dataset`` there and reads the
    result back from a temporary Arrow file. What R prints is shown as it
    comes. R must be installed, with ``Rscript`` on ``PATH`` and the R packages
    ``NBDCtools`` and ``NBDCtoolsData``.

    Parameters
    ----------
    dir_data
        Folder with the tabulated data files.
    study
        ``"abcd"`` or ``"hbcd"``.
    return_mode
        ``"polars_sink"`` or ``"polars"`` for a Polars DataFrame, ``"pd_sink"``
        or ``"pd"`` for a pandas DataFrame, which needs ``pandas`` and
        ``pyarrow``. The two names of a pair do the same.
    **kwargs
        The other arguments of ``NBDCtools::create_dataset``, passed on to R
        unchanged. They must be text, numbers, booleans, ``None``, lists or
        dicts of these; a path object is passed as text.

    Raises
    ------
    NBDCtoolsRError
        If R is not installed or the call fails in R. ``r_message`` holds the
        error message of R.
    RuntimeError
        If ``return_mode`` needs a Python package that is not installed.
    ValueError
        If ``return_mode`` is not one of the values above.
    TypeError
        If an argument cannot be passed to R.
    """
    if return_mode not in _VALID_RETURN_MODES:
        valid = ", ".join(sorted(_VALID_RETURN_MODES))
        raise ValueError(f"Invalid return_mode={return_mode!r}. Valid values: {valid}")

    if return_mode in _PANDAS_MODES:
        # Checked before R starts, because building the dataset can take minutes.
        for module in ("pandas", "pyarrow"):
            try:
                importlib.import_module(module)
            except ImportError as err:
                raise RuntimeError(
                    f"return_mode={return_mode!r} requires optional dependency {module!r}. "
                    "Install it to use this mode."
                ) from err

    rscript = shutil.which("Rscript")
    if rscript is None:
        raise NBDCtoolsRError(
            "create_dataset runs R, and no Rscript was found on PATH. "
            "Install R, or use create_dataset_py, which works without R."
        )

    with tempfile.TemporaryDirectory(prefix="nbdctools-") as tmp:
        script_path = Path(tmp, "create_dataset.R")
        args_path = Path(tmp, "args.json")
        out_path = Path(tmp, "dataset.arrow")
        error_path = Path(tmp, "error.txt")

        script_path.write_text(_R_SCRIPT, encoding="utf-8")
        with open(args_path, "w", encoding="utf-8") as f:
            json.dump({"dir_data": dir_data, "study": study, **kwargs}, f, default=_json_default)

        last_lines: collections.deque[str] = collections.deque(maxlen=20)
        with subprocess.Popen(
            [rscript, script_path, args_path, out_path, error_path],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        ) as r_process:
            try:
                for line in r_process.stdout:
                    sys.stdout.write(line)
                    last_lines.append(line)
            except BaseException:
                # Also on Ctrl-C: R must not keep running after the call is given up.
                r_process.kill()
                raise

        if r_process.returncode != 0:
            if error_path.exists():
                r_message = error_path.read_text(encoding="utf-8", errors="replace").strip()
            else:
                # R ended without reaching its error handler, for example when
                # the system stopped it for using too much memory.
                r_message = "".join(last_lines).strip()
            raise NBDCtoolsRError(
                f"NBDCtools::create_dataset failed in R (exit status {r_process.returncode}): {r_message}",
                r_message=r_message,
            )

        if return_mode in _PANDAS_MODES:
            import pandas as pd

            return pd.read_feather(out_path)
        # Not read_ipc: polars 1 needs memory_map=False there, or the result
        # stays tied to this temporary file, and polars 2 rejects that
        # argument. Collecting a scan loads the file into memory on both.
        return pl.scan_ipc(out_path).collect()
