# record Module

The core orchestration layer for AscendC Kernel simulation recording. It splits CLI argument parsing, path computation, subprocess execution, artifact archiving, report generation, and terminal presentation into submodules with independent responsibilities, which are chained by `CannsimRecord` in `record.py` through a three-stage pipeline.

## Directory Structure

```text
record/
├── __init__.py       # Public entry: record(), RecordConfig
├── config.py         # RecordConfig data class + CLI argument normalization
├── paths.py          # Ascend toolchain / CA Model / output directory path resolution
├── runtime.py        # Running directory creation + subprocess environment variable construction
├── launch_spec.py    # User application input normalization (LaunchSpec data class)
├── runner.py         # Subprocess execution + Dashboard real-time monitoring
├── artifacts.py      # Simulation artifact archiving + internal directory cleanup
├── auto_report.py    # Automatic report generation after success
├── presentation.py   # Terminal UI: banner, stage markers, summary blocks
├── record.py         # Main orchestrator (CannsimRecord three-stage pipeline)
```

## Module Flow Diagram

```mermaid
flowchart TD
    api["__init__.py<br/>*public* record(), RecordConfig"] --> config["config.py<br/>RecordConfig / *CLI argument normalization*"]
    api --> orchestrator["record.py<br/>CannsimRecord *main orchestrator*"]
    config --> orchestrator

    orchestrator --> launch["launch_spec.py<br/>*build LaunchSpec*"]
    orchestrator --> stage1["Stage 1<br/>*argument / SoC / core validation*"]
    stage1 --> paths["paths.py<br/>*resolve Toolkit / CA Model / output directories*"]
    paths --> stage2["Stage 2<br/>*create target_dir / record_dir*"]
    stage2 --> runtime["runtime.py<br/>*prepare running directories / subprocess environment variables*"]
    runtime --> runner["runner.py<br/>*start USER_APP / Dashboard monitoring*"]
    runner --> artifacts["artifacts.py<br/>*archive instr.bin / log / run_log*"]
    artifacts --> summary["presentation.py<br/>*stage output / summary display*"]

    orchestrator --> summary
    orchestrator --> auto_report["auto_report.py<br/>*optionally generate a report after success*"]
```

## Three-Stage Pipeline

`CannsimRecord.run()` executes three stages in order. If any stage fails, execution terminates:

| Stage | Method | Responsibilities | Key Dependencies |
|------|------|------|----------|
| Stage 1 | `stage1_parameter_check` | Validate `RecordConfig` arguments; resolve the core list and SoC version | `config`, `soc_info` |
| Stage 2 | `stage2_define_paths` | Resolve Ascend toolchain paths and CA Model paths, and create output directories | `paths` |
| Stage 3 | `stage3_execute` | Write SoC metadata → prepare running directories → build the environment → execute the subprocess → archive artifacts | `runtime`, `runner`, `artifacts` |

## Submodule Details

### config — Recording Configuration

- **`RecordConfig`** — a dataclass that holds all recording arguments translated from the CLI:
  `user_app`, `output`, `soc_version`, `gen_report`, `user_option`, `object_file`, `core_id`, `timeout`
  (`timed_out` is a status backfilled after `record()` finishes; it is not an input argument).
- **`parse_duration(raw)`** — normalizes the timeout duration to seconds: only seconds are accepted, either as a plain number (for example `90` or `1.5`) or with the `s` suffix (for example `30s`, case-insensitive); `0` means no limit; other forms such as minutes/hours (`30m`, `2h`) and negative numbers raise `ValueError`.
- **`resolve_timeout(cli_value, env)`** — resolves the effective timeout: explicit CLI value > `$NPUSIM_TIMEOUT` > 0 (no limit).
- **`build_record_config_from_args(args)`** — constructs a `RecordConfig` from an argparse Namespace.
- **`normalize_gen_report(raw)`** — normalizes the `--gen-report` argument (`True → "true"`, `False → ""`, `"vf"` → `"vf"`).

### paths — Path Resolution

- **`RecordPaths`** — a frozen dataclass: `ascend_toolkit_path`, `ca_model_path`, `target_dir`, `record_dir`, `cannsim_log`.
- **`resolve_record_paths(output, soc_version, launch)`** — reads the `ASCEND_TOOLKIT_HOME` environment variable, constructs the CA Model path, and creates the timestamp-named `target_dir` and `record_dir`.
- **`RecordPathError`** — a custom exception that carries a `context` dictionary for diagnostic output.

### runtime — Running Environment

- **`prepare_runtime_dirs(app_cwd, target_dir)`** — creates `log/`, `log/ub_log/`, and `run_log/` under `app_cwd`, and `record/log_ca/` under `target_dir`.
- **`build_execution_env(...)`** — builds the subprocess environment: injects the CA Model path into `LD_LIBRARY_PATH`, sets `CORE_ENABLE_MASK` (a hexadecimal mask), `CAMODEL_LOG_PATH`, and `STARS_LOG_PATH`; sets `TASK_QUEUE_ENABLE=0` for Python launches.

### launch_spec — Launch Specification

- **`LaunchSpec`** — a frozen dataclass: `raw`, `kind` (binary / script / command), `label`, `argv`, `cwd`, `asset_roots`, `is_python`, `executable_path`.
- **`build_launch_spec(raw_user_app, user_option, cwd)`** — determines whether the user input is a local file or a shell command, automatically detects ELF / Python / Shell scripts, and generates a structured launch specification.

### runner — Subprocess Execution

- **`RunResult`** — a dataclass: `success`, `dashboard`, `stderr_tail`, `interrupted`, `timed_out`, `returncode`.
- **`run_user_app_with_dashboard(argv, env, cwd, log_path, title, timeout=0.0)`** — launches the subprocess with `start_new_session=True`; stdout/stderr reader threads write logs and feed the Dashboard at the same time; on `KeyboardInterrupt`, the process group is terminated (escalating from SIGTERM to SIGKILL).
- **Timeout protection** — when `timeout > 0`, the main thread `wait(timeout)` triggers `_terminate_process_group` as soon as the time is up (SIGTERM → 5s grace period → SIGKILL), and `RunResult.timed_out` is passed back; timing starts at subprocess Popen and covers only the simulation execution segment. Configurations/events before and after the timeout are written to `npusim.log` as `[npusim]` marker lines, and a timeout-triggered termination is treated as a failure even if the exit code is 0.

### artifacts — Artifact Archiving

- **`archive_assets(record_dir, asset_names, asset_roots, on_fail_delete)`** — moves simulation artifacts from the running directory to `record_dir`; if `record_dir` is unavailable and `on_fail_delete=True`, the leftover artifacts are deleted.
- **Automatic AI Core object archiving** — when a local ELF binary is launched and `msobjdump` exists in the environment, record extracts the device ELF to `record/aicore_objects/`; an extraction failure only raises a warning and does not block the simulation. Python, shell commands, and non-ELF scripts are not extracted for now.
- Plain `"/path/to/ELF --args"` invocations (including CSL) also use binary mode. Shell expressions, interpreter commands and scripts retain their existing launch mode.
- **`cleanup_internal_dirs(record_dir)`** — a final cleanup utility: removes `log/`, `log_ca/`, and `run_log/` from the archive directory; the main recording flow calls it automatically after the summary and auto-report.

### auto_report — Automatic Report

- **`generate_auto_report(record_dir, target_dir, gen_report, core_id, object_file)`** — calls `report.generate_report` after a successful recording; enables `export_vf` when `gen_report == "vf"`.
- When `--object-file` is not explicitly passed, prof selects the device ELF from `aicore_objects/` based on the exact symbols of the current kernel; one ELF containing multiple kernels and multiple ELFs are supported. On missing or ambiguous matches, no wrong selection is made, and object-dependent analysis for that kernel is disabled. The `.user-app` in legacy directories serves only as the source for extracting device ELFs, and the host ARM ELF is not passed to prof directly.
- With recorded instruction encodings, selection verifies every executed PC/code pair against ELF disassembly. Runtime/debug names can identify an inlined helper instead of the entry symbol; when names differ, selection requires a unique object and executed global entry group (`_mix_aic`/`_mix_aiv` form one group). Missing/conflicting encodings, mismatched code and ambiguous candidates disable object-dependent analysis. Helper 128-bit SIMT word order and zero-padded 32-bit encodings are normalized before comparison.
- Recorded PCs are relative to the launched entry, which may be nonzero in a shared ELF. Selection verifies `record_pc + entry_pc`; object import translates the selected instructions, functions and basic blocks back to launch-relative addresses once. `KernelInfo.object_entry_pc` preserves the offset for ELF/DWARF queries. Recorded address fields are not rewritten.
- Extraction has a timeout limit. Failed or incomplete artifacts are not used automatically and do not overwrite existing archives. After the record directory is copied, the original app is no longer required. This feature only provides automatic object archiving and an analysis entry, without adding new Roofline algorithms; source mapping still requires DWARF. The PC identity in the current detection includes only the core, not the kernel launch. In multi-kernel archiving scenarios, a warning is raised and detection source line annotation is skipped (detection still runs); the per-kernel object analysis of prof is not affected.

### presentation — Terminal Presentation

- Banner: `print_start_banner()`.
- Stage markers: `print_stage_ok(idx, name, extra)` / `print_stage_fail(idx, reason, context)`.
- Stage 3 preamble: `print_stage3_preamble(...)` — reference baseline table + launch specification summary.
- Summary: `print_record_summary(state, success)` — status line, artifact locations, warnings, tail of the failure log, and next-step hints.
- Helpers: `fmt_accent()`, `now_local_str()`, `fmt_returncode()`.

## Usage

```python
from pathlib import Path

from npusim.core.record import record, RecordConfig

cfg = RecordConfig(
    user_app="./my_kernel",
    output=Path("./out"),
    soc_version="Ascend950",
    gen_report="true",
    user_option="",
    object_file="",
    core_id="0",
)

result = record(cfg)   # Run the three-stage pipeline and print the terminal UI
```

## Design Highlights

1. **Separation of responsibilities** — configuration, paths, environment, execution, archiving, reports, and presentation each have an independent submodule; `record.py` only orchestrates.
2. **Structured data passing** — data is passed between stages through dataclasses such as `RecordConfig` / `RecordPaths` / `LaunchSpec` / `RunResult`; paths and launch specifications use frozen dataclasses to express immutable results.
3. **Graceful interruption** — `runner` converts `KeyboardInterrupt` into process group termination; `CannsimRecord` records the interruption state and displays the captured progress in the summary.
4. **Timeout protection** — `--timeout` / `$NPUSIM_TIMEOUT` sets the maximum simulation duration; the main thread `wait(timeout)` makes a single-point decision, a timeout follows the same partial archiving path as a failure, and the terminal Summary and `npusim.log` use the TIMEOUT label to indicate the timeout cause.
5. **CI-friendly** — set `NPUSIM_NO_DELAY=1` to skip the delays between stages and speed up automation scenarios; the legacy variable `CANNSIM_NO_DELAY=1` is still compatible.

## Feature selection and collection

`record --feature-list` selects optional analyses using comma-separated names.
Without an explicit selection, the default list is:

```text
scalar-ipc,vec-ipc,simd-perf,simd-sampling,memory-utilization,roofline,sol,bubble,call-stack
```

`record` and `ktest` derive `CANNSIM_COLLECT` from the selected features. The
list above requires `instr,mem,ub,ccu,pmu,simd,simt,spr,icache,ddr`. `all` is never selected automatically.
An explicit `CANNSIM_COLLECT` is preserved exactly, including an empty value.

```bash
# Default feature list; generate a report after recording.
npusim record ./app -s Ascend950 -n 0 -g

# Only Roofline and scalar IPC plus base data; collect instr,ub,ccu,simt,spr.
npusim record ./app -s Ascend950 -n 0 -g --feature-list scalar-ipc,roofline

# Base report, including available Source/Assembly; collect instr,ccu,simt,spr.
npusim record ./app -s Ascend950 -n 0 -g --feature-list ''

# Analyze previously collected inputs; cannot add missing collection data.
npusim report -e /path/to/recording -n 0 --feature-list roofline

# Select Speed of Light as the only optional analysis; collect instr,ccu,simt,spr,ddr.
npusim record ./app -s Ascend950 -g --feature-list sol
```

Without a CLI feature list, an explicit `BIPROF_OPTS` replaces the entire default
feature set. `BIPROF_OPTS=''` disables optional defaults. An explicit feature list
overrides environment feature flags while retaining other backend settings.
The `-g` / `-g vf` report trigger remains available. `critical-path` and
`vf-report-json` are not defaults; VF JSON requires an explicit request such as
`-g vf` or `--feature-list vec-ipc,vf-report-json`. Multi-chip implicit defaults
omit scalar/vector IPC.

Base collection includes `instr,ccu,simt,spr` for BiProf's existing base analyses,
including queue utilization and dispatch information. This `ccu` dependency is independent of optional critical-path.
The default optional features include `bubble`; its cache-miss classification
requires the `icache` collector. `smart-pipes` is explicit opt-in. The required
`vec-ipc`, `memory-utilization`, `roofline`, `sol` and `simd-perf` are all defaults.
Only existing BiProf analysis flags are used; `--feature-list` is the selection
interface and no separate SIMT, SPR or ICache analysis options are introduced.

See the [complete feature/category map](../../prof/docs/command_line_features.md)
for input tables, additional trace details requiring explicit collection,
selection priority and kernel-specific missing-data behavior.
