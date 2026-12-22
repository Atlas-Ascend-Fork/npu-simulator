# prof_demo

The JSON report submodule of `npusim`. Its algorithms are extracted from the deleted `cannsim/prof`, use only the standard library, and do not require the CANN toolkit, collectors, or Plotly. `npusim report` / `npusim record -g` call into this module through `npusim.core.report`.

`cannsim` remains the wheel distribution name and shares the CLI entry with `npusim`; this document keeps the `cannsim` name when describing historical source paths or compatible command behavior.

## Running

Python 3.7+ is supported, and only the standard library is used. The SQLite linked to `sqlite3` must be 3.8.0 or later (`PRAGMA query_only` support is required), and the JSON1 extension is not required. Run the following in the repository root directory:

```bash
python3 -m npusim.prof_demo \
  --input-db /path/to/0000_gather.db \
  --output /path/to/new_reports
```

`--input-db` can also point to a directory containing `.db` files, which are processed one by one in filename order. Currently `v100` and the two-table fact contract `contract_version=6/7` are supported: `KernelInfo` and `ExecutedInstructions`, where `ExtendParams` provides decoding semantics. There is no raw log parsing or fallback to legacy database formats.

The only artifacts are:

```text
new_reports/
  kernel_0000_gather_reports/
    core_0_tracing_report_0.json[.gz]
    aicore_utilization.json
    summary.json
    0000_gather_vf_report.json   # Only when --vf-report-json is enabled and the DB contains VF/VFI/VF_SIMT calls
```

The VF report filename uses the filename stem of the respective input DB (consistent with the original module), not the kernel name.

The output directory must not exist; existing directories are neither overwritten nor cleared. If DBs in the same batch produce the same kernel directory name, an explicit error is raised. The generation stage is published in a temporary directory after it completes, so a failed analysis does not publish output with missing reports. Logs are written only to the terminal, and no log file is generated. The input DB is attached in SQLite `mode=ro` mode, derived analysis data exists only in memory, and no `analysis.db` is left behind.

It is packaged together with `npusim` and is no longer a standalone package under the repository root.

## Arguments

| Argument | Default Value | Description |
|---|---|---|
| `--core-id` | `all` | `all`, `0`, and `0-2,5`; intersected with existing cores, and an error is reported when there is no match. The original `cannsim report` processes only core 0 by default, see below |
| `--json-max-size` | `524288000` | Target size of trace shards; `-1` disables sharding |
| `--no-ticks-to-ns` | Disabled | Compatible with the original behavior, displaying 1 tick as 1 ns |
| `--vf-report-json` | Disabled | Additionally exports `<db_stem>_vf_report.json`, corresponding to the original `npusim.prof report --vf-report-json`; the file is not generated when there are no SIMD/SIMT VF IPC results. When disabled, the other artifacts are byte-identical to those before this feature was added |

`--core-id` defaults to `all`, which differs from the original upper-level entry: when `cannsim report` calls `npusim.prof`, it passes `core_id or "0"` (`cannsim/core/report/report_path.py`), that is, only core 0 is processed when no value is specified. To align with the default results of `cannsim report`, explicitly pass `--core-id 0`.

The aggregated IPC of every VF and VF_SIMT call is computed by default, so `--vf-report-json` can take effect alone. The overall scalar IPC is computed on demand in the VF JSON. The legacy IPC window arguments are still accepted but have no effect.

Execution follows the DB/core order, without a process pool or `-j`. Memory usage depends on the DB and the number of events in a single core; shards are not generated in a streaming manner, and constant memory usage is not guaranteed.

Sharding follows the original payload size estimation and duplicates metadata so that each shard can be opened independently; oversized metadata or a single oversized event may make the file exceed the target. Automatic gzip is applied when the serialized text length exceeds 5 MiB. Timestamps use microseconds as agreed by the Chrome Trace convention, and `displayTimeUnit` remains `ns`.

## Preserved Semantics

- Instruction timeline, public instruction arguments, synchronization buffer/flag flow, aggregated IPC of VF calls, and unit utilization counters.
- `aicore_utilization.json` contains the active **span** of each core/subcore and its proportion of the global span, not the busy rate of the union of intervals.
- The summary preserves kernels, pipeline utilization, diagnostics, scalar/vector instruction statistics, cache fields, 13 types of bandwidth candidates, pipeline overlap rates, and SIMD VF metrics. Bandwidth items without transactions are still omitted.
- The legacy core selection semantics are preserved: traces, pipe utilization, scalar IPC, and unit counters are filtered by the selection; occupancy, VF IPC, and other kernel-level summaries still cover all cores. It is not a global filter.
- Raw encodings/operands are not output, and the toolkit's `exclude_instr.toml` is not read. Comparison baselines should use ordinary traces without external exclusion configurations loaded.
- The VF report JSON structure, ordering, rounding, and original semantics all follow `cannsim/prof/src/backend/vf_export.py` (version `1.2`), including the original quirks: `timeline` covers only `VF` calls (excluding `VFI`/`VF_SIMT`), function PC lookup is not filtered by core, and the VF list covers all cores. Output values are all finite, and `allow_nan=False` is never triggered; the original writes with `ensure_ascii=False`, while this module uses the default `ensure_ascii` consistent with the other reports, so the bytes may differ but the JSON parsing results are the same (the bytes are also the same when all output fields are ASCII).
- `kernel.scalar_ipc_overall` is computed by the minimally restored original `scalar_ipc_analyzer` and is no longer written to the `AnalysisSummary` table: for the cores selected by `--core-id`, each subcore takes the non-RVEC instruction count / `MAX-MIN(ExecInstrTickStart)` (under the two-table contract, `DispatchTime` is always empty, and the original `COALESCE` is equivalent to `ExecInstrTickStart`), subcores with a span of 0 are skipped, subcores are averaged first and then cores are averaged, `round(..., 2)` is applied, and the output is a string (the original value is written to a VARCHAR column and read back as TEXT, for example `"0.07"`). Boundary case: if all subcores of a selected core have a span of 0, the division-by-zero failure of the original analyzer is swallowed by the framework and no metric is written, exported as `null`; this module explicitly returns `null`, the result is the same, and the normal path is unchanged.

## Removed Content and Known Limitations

It does not include SVG/HTML/warp utilization reports, Plotly/architecture diagram templates, collector version detection, smart-pipe queue splitting, the multi-layer launcher/manager framework, performance logs, units-usage/roofline analyses without consumers, or the `AnalysisSummary` table (the overall scalar IPC is computed on demand only as a VF JSON field).

The current two-table contract has no producers for events such as cache/dispatch/region/debug/warp, so the placeholder empty tables, JOINs, and empty tracks are removed. `cache` still returns the original `0/null`; the SIMD VF zero-value fields caused by missing clock/name histograms also remain unchanged and **must not be interpreted as actually measured zeros**.

SIMT leaf instructions `SIMT_*` are grouped by the helper `ExtendParams.warp_id`, displayed on a separate WARP track, with core/subcore isolation preserved. Event arguments include the recorded `warp_id` and `sch_id`; instructions without a warp ID (for example, block-level barriers) stay on the original RVEC track, and no warp is inferred. `VF_SIMT` calls are still displayed separately.

Comparison allows deleting metadata-only empty tracks, renumbering PIDs, and ignoring the per-instruction IPC field of legacy traces. All other valid events and metrics should be consistent. A zero global span rejects generation, an imbalance ratio that cannot be computed is `null`, and a proportion without scalar instructions is `0`.

## Testing

```bash
python3 -m unittest tests.test_core.test_prof_demo -v
# The same tests are used in the Python 3.7 environment:
python3.7 -m unittest tests.test_core.test_prof_demo -v
```

The tests cover multiple cores, SIMD, DMA, CUBE/FIXP arguments, synchronization flows, read-only source DBs, output whitelists, compressed shards, window/zero-duration boundaries, invalid JSON, duplicate output, multiple DBs, Python 3.7 syntax, the absence of the SQLite JSON1 extension, and running outside `cannsim`/site-packages.

Optional real sample comparison is supported. `cannsim/prof` has been deleted, so the baseline can only use report directories saved before the deletion:

```bash
PROF_DEMO_SAMPLE_DB=/path/to/0000_gather.db \
PROF_DEMO_BASELINE_DIR=/path/to/legacy/results/kernel_0000_gather_reports \
python3 -m unittest tests.test_core.test_prof_demo.SampleParityTest -v
```

You can also use an artifact directory of `cannsim report` (for example `report/results/0000_gather_reports`) as the baseline: its traces are renamed to `core_<N>/trace_core<N>.json[.gz]`, and the tests recognize both naming conventions recursively. However, `cannsim report` processes only core 0 by default, so a multi-core DB requires it to be generated with all cores; otherwise, its traces/summary differ from the default `all` of this tool.

The comparison covers the parsing results of summary/occupancy (when the baseline contains `*_vf_report.json`, it is also regenerated with `--vf-report-json` to compare the parsing results and filenames), as well as the multiset of valid trace events after PID numbering differences are ignored; an error is reported directly when the baseline trace events are empty; it also verifies that the source DB SHA-256 is unchanged.
