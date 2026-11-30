# R wrapper (`create_dataset`)

The R wrapper function `create_dataset` provides a convenient interface for Python users to
create datasets with exactly the [same functionality as the R version](https://software.nbdc-datahub.org/NBDCtools/reference/create_dataset.html).
It runs R in the backend to leverage its data manipulation capabilities,
while providing a Pythonic interface for ease of use. Therefore, an R installation and the R packages are required.
See the [installation guide](../installation.md#r-backed-wrapper) for details on setting up the R environment and dependencies.

## Use the R wrapper

```python
from nbdctools import create_dataset
# Example usage
create_dataset(
    dir_data="/path/to/tabulated/data",
    study="abcd",
    vars=["var1", "var2", "var3"],
    tables=["table1", "table2"],
    release="latest",
)
```

`create_dataset` accepts all the same arguments as the R version and forwards them to `NBDCtools::create_dataset`.
All arguments must be passed by name; positional arguments are not supported.

Pass the arguments as plain Python values: text, numbers, `True` or `False`, `None` (R's `NULL`),
and lists or dicts of these. A list of text becomes an R character vector. `dir_data` may also be
a `pathlib.Path`.

## How it runs

Each call starts R, runs `NBDCtools::create_dataset` there and reads the result back from a
temporary Arrow file, which is deleted afterwards. The messages and warnings of R are printed
as they appear. If R fails, `create_dataset` raises `NBDCtoolsRError` with the message R gave.

- R starts fresh for every call and nothing is kept between calls, so a second call in the
  same Python session takes as long as the first.
- The temporary file is written to the system's temporary folder. If that folder is short of
  space for a large dataset, point the `TMPDIR` environment variable at another folder before
  starting Python.
- No Python package links to R. Installing and importing `nbdctools` therefore works without R,
  and R is only needed when `create_dataset` is called.

## Return Modes

`create_dataset` returns a Polars DataFrame by default and a pandas DataFrame on request.

```py
create_dataset(..., return_mode="polars_sink")  # default
```

| Mode | Output | Requirements |
| --- | --- | --- |
| `polars_sink` (default), `polars` | Polars DataFrame | none |
| `pd_sink`, `pd` | pandas DataFrame | Python `pandas` and `pyarrow` |

The two names in a row do the same. A pandas mode checks for `pandas` and `pyarrow` before R
starts, so a missing package does not cost you the time of building the dataset.

Both results come from the same Arrow file, so they hold the same values:

- Categorical variables are categoricals, with the categories R holds.
- Dates and timestamps are dates and timestamps.
- A missing value is a missing value (`null` in Polars, `NaN` or `NaT` in pandas). For pandas
  this turns an integer variable with missing values into a column of floating point numbers.

Read the [benchmark results](benchmark.md) for timings.

### Changes in 1.0.6

Up to version 1.0.5, `polars` and `pd` were separate modes that converted the dataset in memory.
They were several times slower and returned other types than the `*_sink` modes. Since 1.0.6
they return what the `*_sink` modes return:

| | `polars` up to 1.0.5 | `pd` up to 1.0.5 | Since 1.0.6 |
| --- | --- | --- | --- |
| Categorical variable | text | categorical | categorical |
| Date | number of days since 1970-01-01 | number of days since 1970-01-01 | date |
| Timestamp | text | timestamp | timestamp |
| Missing integer | missing | **`-2147483648`** | missing |
| Missing decimal number | `NaN` | `NaN` | missing |
| Missing text | missing | an `NA_character_` object | missing |

!!! warning "Missing integers with `return_mode=\"pd\"` up to 1.0.5"
    `return_mode="pd"` returned `-2147483648` where an integer variable had no value. If you
    built a dataset in this mode with an earlier version, please rebuild it, or treat that
    number as missing. The other three modes were not affected.