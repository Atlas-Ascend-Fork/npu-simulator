# Call stacks data format

The Ascend950 (`v100`) profiler maps a launch-relative instruction address
(PC) to a call path. Every execution of a mapped PC in that launch uses the
same path. Use the SQLite tables or their CSV exports for structured frame
data and the instruction trace for display.

## Generation and availability

`call-stack` is enabled by default for single-chip and multi-chip reports.
To select it as the only optional analysis:

```bash
npusim record ./app -s Ascend950 -n 0 -g --feature-list call-stack
npusim report -e /path/to/recording -n 0 --feature-list call-stack
```

An explicit `--feature-list` replaces the defaults and takes precedence over
feature flags in `BIPROF_OPTS`. For example, `--feature-list roofline` leaves
call stacks disabled even with `BIPROF_OPTS=--call-stack`. When the CLI list
is omitted, `BIPROF_OPTS=--call-stack` selects call-stack analysis. See the
[feature dependency map](command_line_features.md) for selection precedence.

The analysis uses the base `instr` data and requires no additional simulator
collection category. It joins `AsmMetrics` with `Functions` using each
function's PC range. To symbolize the PCs and recover inline frames, provide
a matching device ELF built with debug information (`-g`) and put
`llvm-addr2line` or `llvm-symbolizer` on `PATH`. Report generation can resolve
the ELF from archived device objects or accept an explicit `--object-file`.
The symbolizer uses ELF addresses. The analyzer adds the selected kernel's
entry PC to the recorded PC before symbolization and subtracts it from the
returned address before storing the mapping.

A report can have partial or empty stack data. Check `AnalysisState` for
`AnalysisName = 'call_stack_analyzer'` and check for frame rows for the PC
being displayed. An analyzer can finish successfully without usable frames.
File and line data can be unavailable even when a function is present.

## SQLite and CSV

The tables are stored in the per-kernel-launch report database. IDs are local
to that database and may change when the report is regenerated. A
`.npu-rep` archive exports non-empty tables as `<TableName>.csv`. Use the
archive manifest to check export status. Parse numeric identifiers as
integers and preserve empty fields for unavailable values.

| Table | Columns | Meaning |
| --- | --- | --- |
| `CallStackIDs` | `SourceInstrAddr`, `CallStackId` | One mapping per static PC. `CallStackId` identifies the path ending at the attributed function. |
| `CallStacks` | `StackId`, `StackLevel`, `CallFunctionId`, `CallSiteLine` | One row per frame in a path. Levels start at 1 and increase from the outermost displayed frame to the innermost. The synthetic root is omitted. |
| `CallFunctions` | `CallFunctionId`, `SourceFileId`, `FunctionName` | Function node with a display name and an optional link to `SourceFiles.SourceFileId`. The same function name may appear in several contexts. |
| `SourceFiles` | `SourceFileId`, `SourceFilePath` | Path associated with the function's debug information. Source text, when available, is exported separately. |
| `CallGraph` | `CallFunctionId`, `ChildFunctionId`, `CallSiteLine` | Edge from caller to callee. Both IDs refer to `CallFunctions.CallFunctionId`. |
| `CallGraphMetrics` | `CallFunctionId`, `SelfExecutionCount`, `SelfTickCount`, `TotalExecutionCount`, `TotalTickCount` | One row per function node. Self metrics come from instructions attributed to that node. Total metrics add the corresponding values from its descendants. |

`CallSiteLine` comes from the incoming call-graph edge. It can be NULL when
the edge has no source line, such as an edge from the synthetic root. The
file path belongs to the displayed function, while the call-site line can
come from its caller. For the source location of the instruction itself, use
the [Source/Assembly mapping](source_assembly_data_format.md).

Execution counts and tick counts are sums of instruction metrics from
`AsmMetrics`. Tick counts can include overlapping instruction intervals.

To look up the frames for a PC:

```sql
SELECT s.StackLevel,
       f.FunctionName,
       sf.SourceFilePath,
       s.CallSiteLine
FROM CallStackIDs AS ids
JOIN CallStacks AS s ON s.StackId = ids.CallStackId
JOIN CallFunctions AS f ON f.CallFunctionId = s.CallFunctionId
LEFT JOIN SourceFiles AS sf ON sf.SourceFileId = f.SourceFileId
WHERE ids.SourceInstrAddr = :pc
ORDER BY s.StackLevel;
```

An empty result means no frames are available for this PC. Use the same
joins and ordering for CSV data.

## Chrome Trace JSON

The default instruction trace includes `traceEvents[].args.stack` on its
detailed instruction events. It is an array of display strings in ascending
stack-level order. Each string uses the format
`<file path>:<call-site line>\n(<function name>)\n`. The formatter can emit the
literal text `None` for missing fields. An empty array indicates unavailable
frames. Other event types can omit the field.

The schema and export behavior are defined in
[bridge.sql](../src/sql/bridge.sql), [analysis.sql](../src/sql/analysis.sql),
[CallStackAnalyzer](../src/backend/analyzers/call_stack_analyzer.py) and the
[default trace builder](../src/frontend/tracing/chrome_tracing_default.py).
