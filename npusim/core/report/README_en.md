# Report Module

The performance analysis report generation module, which generates structured reports from simulation execution artifacts.

## Architecture Overview

```text
report/
├── __init__.py               # Module entry, exports generate_report / report
├── report.py                 # CLI entry & main orchestration logic
├── report_path.py            # File system and path utilities (search, parse, reorganize)
├── report_strategy_base.py   # Abstract strategy base class + backend availability detection
└── report_strategy_impl.py   # Concrete strategy implementations + execution chain
```

## Core Design: Strategy Pattern

Report generation uses the **strategy pattern** and executes the currently available report backend through `FallbackChain`:

```text
BiProfModuleStrategy
(*high-fidelity HTML reports*)
```

| Backend | Dependencies | Output | Fidelity |
|------|------|------|--------|
| BiProfRunner module | Pure Python (standard library) | HTML/JSON reports + tracing JSON | High |

> The legacy design contained additional report backends; the current implementation no longer searches for or invokes them.

### File Responsibility Division

| File | Responsibilities | Key Symbols |
|------|------|----------|
| `report_strategy_base.py` | Abstract base class `ReportStrategy`, backend detection (lazy import of BiProfRunner), and SoC→Arch mapping | `ReportStrategy`, `get_biprof_runner_module()`, `SOC_TO_ARCH` |
| `report_strategy_impl.py` | Concrete strategy class `BiProfModuleStrategy`, execution chain `FallbackChain`, and backward-compatible aliases | `REPORT_CHAIN`, `_REPORT_CHAIN` |
| `report_path.py` | Path resolution and validation, instr.bin / log_ca lookup, BiProfRunner argument construction, core_id parsing, report directory reorganization, and tracing report collection and renaming | `_resolve_paths()`, `_find_instr_bin()`, `_build_biprof_args()`, `_reorganize_reports_by_core()`, `_collect_trace_reports()` |
| `report.py` | Main orchestration `generate_report()`: path resolution → log source lookup → core_id parsing → argument construction → backend execution → artifact reorganization | `generate_report()`, `report()` |

### Why Are base and impl Separate?

`report_strategy_base.py` contains only abstract definitions and dependency detection, and **does not import any concrete strategy class**. Therefore:

- Modules that only need to determine backend availability do not accidentally trigger the re-import chain of BiProfRunner.
- Concrete strategy implementations can be modified independently without affecting the stability of the base class and detection logic.

## Main Flow (`generate_report`)

```text
① *Resolve and validate paths* (_resolve_paths)
② *Find log sources*: instr.bin *takes precedence* → log_ca/ fallback
③ *Parse* core_id
④ *Build* biprof_args → _REPORT_CHAIN.execute()
⑤ *Post-process the artifact directory structure*:
   - *Reorganize the per-core files under* kernel_*_reports/
⑥ *VF report JSON is exported by the BiProf backend within the DB connection lifecycle* (`--vf-report-json` *is passed through when* export_vf=True)
```

## Directory Structure Conventions

### Input (export Directory)

```text
export/
├── instr.bin          # Preferred log source (binary format)
├── log_ca/            # Fallback log source (text format)
└── record/            # New directory structure compatibility
    ├── instr.bin
    └── log_ca/
```

### Output (output / report Directory)

Before BiProfRunner reorganization:

```text
kernel_0_reports/
    core_0_icache_report.html
    core_0_tracing_report_0.json
    aicore_utilization.json
```

After reorganization (`_reorganize_reports_by_core` executed):

```text
kernel_0_reports/
    aicore_utilization.json              ← *non-per-core files stay in the root directory*
    core_0/
        core_0_icache_report.html
        trace_core0.json                 ← *renamed from* tracing_report
    core_1/
        ...
```

## VF Report JSON Structure

`cannsim/prof/src/backend/vf_export.py` reuses the current DB connection of the BiProf backend to extract data and generates `{db_stem}_vf_report.json`:

```json
{
  "version": "1.2",
  "kernel": { "name", "arch", "frequency_ghz", "exec_time_ns", ... },
  "vfs": [
    {
      "id": 0, "type": "simd|simt",
      "function_pc": "0x...", "call_sites": ["0x..."],
      "executions": N,
      "timing": { "avg_cycles", "min_cycles", "max_cycles", "variance_ratio" },
      "ipc": { "scalar|branch", "exec", "ldst", "total" },
      "instr_profile": { "total_count", "by_pipe": [...] }
    }
  ],
  "timeline": [ { "tick_start", "tick_end", "pc", "name", "pipe", ... } ]
}
```

VFs are sorted by exec IPC from low to high (the ones that need optimization most come first), and both SIMD and SIMT execution modes are supported.
