# Benchmark Results

## Hardware

- CPU: Intel Core i7-13700H
- RAM: 32 GB DDR5 4800 MHz
- Storage: Samsung SSD 980 PRO

## Benchmark Scope

The benchmark compares these methods:

- `R:create_dataset_direct`: Calling `NBDCtools::create_dataset` in a fresh `Rscript` subprocess. The dataset stays in R and only its dimensions cross the process boundary, so this measures assembly in R with no conversion to Python. It is the baseline the other R-backed rows are compared against.
- `create_dataset:polars_sink`: The `create_dataset` wrapper returning a Polars DataFrame (`return_mode="polars_sink"`, the default, or `"polars"`). It starts R, has R write the dataset to a temporary Arrow file and reads that file into Polars.
- `create_dataset:pd_sink`: The wrapper returning a pandas DataFrame (`return_mode="pd_sink"` or `"pd"`), read from the same kind of file.
- `create_dataset_py`: The pure Python `create_dataset_py`, which builds the dataset from tabulated files and metadata without involving R.

## Method

Every timed run executes in its **own operating system process**, so nothing
is reused between runs. Since version 1.0.6 this is also how `create_dataset`
works: it starts a new R session for every call, as the baseline does. Each
R-backed run therefore pays the full price of getting an R session to work:
`NBDCtoolsData` lazy-loads the data dictionary on first use, and R pays
further first-call costs for byte-compilation and method dispatch. Together
that is roughly 6 seconds on this workload (see
[repeated calls](#repeated-calls-and-memory)).

All R-backed methods are called with identical arguments
(`add_labels=False`, `ignore_version_mismatch=True`, `bypass_ram_check=True`),
so the only thing that differs between them is how the dataset reaches
Python. Labels are off because `create_dataset_py` cannot apply them, which
keeps it comparable to the rest.

**What is timed**: the call that produces the dataset, including the metadata
resolution it performs. For `create_dataset_py` that includes `load_metadata`,
because the R methods pay the equivalent cost inside `create_dataset`.

**What is not timed**: Python interpreter startup. Every R-backed row carries
about 0.13s of R interpreter startup inside its timed region, which is
inherent to starting R for the call.

Three timed runs per method, preceded by one untimed run that is discarded.
That run warms the operating system page cache for the data files, which is
shared between processes.

## Dataset

ABCD release 7.0, Parquet format. The selection below produces a dataset of
**139,095 rows × 825 columns**, and every method produced exactly that shape.

```py
TABLES = [
    "sdev_p_vt",
    "covid_p_qtn",
    "mh_y_ksads__bpd",
    "mh_y_sup",
    "fc_y_vs",
    "nc_y_nihtb",
    "ph_y_bld",
    "ph_y_phs",
]

VARS = [
    "ab_g_dyn__design_site",
    "ab_g_dyn__cohort_grade",
    "ab_g_stc__cohort_dob",
]

VARS_ADD = [
    "ab_g_stc__design_id__fam",
    "ab_g_stc__cohort_ethn",
    "ab_g_stc__cohort_sex",
    "ab_g_stc__cohort_acsps",
    "ab_g_dyn__visit_type",
    "ab_g_dyn__visit_age",
    "ab_g_dyn__design_id__school",
    "ab_g_dyn__design_mr__model",
    "ab_g_stc__design_id__fam__gen",
]
```

## Results

| Method | Median (s) | Min (s) |
| --- | ---: | ---: |
| `R:create_dataset_direct` | 15.46 | 15.38 |
| `create_dataset:polars_sink` | 15.95 | 15.82 |
| `create_dataset:pd_sink` | 15.81 | 15.81 |
| `create_dataset_py` | 2.64 | 2.64 |

## What this shows

- **Getting the dataset into Python is nearly free.** Both wrapper rows land
  within half a second of the R baseline, which does no conversion at all.
  Assembly inside R dominates, and writing and reading the Arrow file costs
  almost nothing on top of it.
- **Polars and pandas cost the same.** Choose the return mode by what your
  code needs next, not by speed.
- **`create_dataset_py` is about 6× faster** than the R-backed paths, and
  roughly 1.8s of its 2.64s is `load_metadata` parsing the 14 MB metadata
  file rather than the join itself. It does less, though: it performs the join
  and type casting only, with no labels, value transformations, missingness
  handling or filtering. See [pure Python](pure_python.md) for the full
  comparison of what the two paths cover.

## Repeated calls and memory

Up to version 1.0.5, `create_dataset` kept one R session inside the Python
process. Since 1.0.6 it starts R for every call. Three calls in a row in one
Python session, same dataset and arguments as above, measured once each:

| | 1.0.5 | 1.0.6 |
| --- | ---: | ---: |
| First call (s) | 16.51 | 16.18 |
| Second call (s) | 10.46 | 16.07 |
| Third call (s) | 10.02 | 15.99 |
| Peak memory of the Python process (GB) | 6.88 | 1.40 |
| Peak memory of the R process (GB) | inside the Python process | 3.89 |

- **A first call costs the same. Later calls no longer get faster**, by about
  6 seconds each on this dataset, because the R session is not kept. If you
  build many datasets in one session, ask for all the variables you need in
  one call where you can.
- **Peak memory is lower.** In 1.0.5 the dataset in R, the Arrow file being
  written and the dataset in Python were all held by one process. Now R has
  ended before Python reads the file.

## Notes

- Performance can vary with data location, file format, software versions, and runtime environment.
- These figures were measured on 2026-11-30 with `nbdctools` 1.0.6, `NBDCtools` 1.1.2 and `NBDCtoolsData` 6.0.0 on R 4.6.1 with `arrow` 25.0.1, and Python 3.13 with Polars 2.2.0, pandas 3.1.2 and `pyarrow` 26.0.1. With Polars 1.39.3, pandas 3.0.1 and `pyarrow` 23.0.1 every row came out within 0.11 seconds of the table above.
- `create_dataset` in its default mode returns exactly what version 1.0.5 returned for this dataset, in types and in values. `create_dataset_py` and `NBDCtools` return identical values in all 823 non-identifier columns across all 139,095 rows, as measured on 2026-10-31.
- The figures for `return_mode="polars"` and `"pd"` published before, 172.50 and 28.60 seconds, were for conversions that no longer exist. Since 1.0.6 these two modes are other names for `polars_sink` and `pd_sink`. See [return modes](r_wrapper.md#return-modes).
- `load_metadata` read a 14 MB `lst_dds.rds` saved from `NBDCtoolsData` 6.0.0 with `saveRDS()`.
- Figures published before 2026-10-08 are not comparable and were wrong in two ways. They were recorded on ABCD 6.1 against a pre-fix `create_dataset_py` that silently dropped roughly 41% of the participant-level values it reported. They also timed the four `create_dataset:*` rows in one warm, reused R session while the baseline started cold every time, which made the sink modes look faster than the R call they wrap.
