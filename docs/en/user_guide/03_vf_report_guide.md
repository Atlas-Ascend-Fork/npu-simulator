# npusim record -g vf User Guide

## 1. VF Introduction

A VF (Vector Function) is the core compute unit of a Vector Core, consisting of a group of consecutive vector instructions. During kernel execution, VFs execute serially, and the slowest VF determines the overall performance.

The core metric for measuring VF performance is IPC (Instructions Per Cycle), where the **exec component** reflects the utilization of the vector execution compute power. The theoretical limit is 2 (dual-issue).

VFs are divided into two categories by execution mode:

- **SIMD** (`type: "simd"`) — the IPC components are scalar / exec / ldst
- **SIMT** (`type: "simt"`) — the IPC components are branch / exec / ldst

`vf_report.json` outputs only **objective data** directly computed from the simulation DB (IPC, timing, instruction composition, and instruction timeline), without subjective rating or bottleneck classification. Bottleneck determination is left to the user (a person or an agent).

---

## 2. Usage

### 2.1 Command

```bash
npusim record -s Ascend950 -g vf <user_app>
```

`vec-ipc` is enabled by default, but `vf-report-json` is not, so plain `-g`
does not export VF JSON. Use `-g vf` above, or select it explicitly:

```bash
npusim record -s Ascend950 -g --feature-list vec-ipc,vf-report-json <user_app>
```

VF IPC/JSON itself requires `instr` data; the base analyses also collect `ccu,simt,spr`.
When no CLI feature list is specified, a custom `BIPROF_OPTS` replaces the entire default feature set; an empty value disables the optional default features.
For the complete default features and override rules, see the [User Guide](01_user_guide.md#default-collection-and-analysis-options).

### 2.2 Output Location

```text
npusim_out/
└── npusim_<timestamp>_<kernel>/
    ├── record/                                       # Simulation data (*.db, instr.bin, and more)
    └── report/
        └── results/                                  # Simulation report directory
            └── <NNNN>_<kernel_name>_reports/         # One directory per kernel launch (4-digit launch number + kernel name)
                ├── summary.json                      # Performance analysis summary
                ├── aicore_utilization.json           # AI Core utilization report
                ├── core_<M>/trace_core<M>.json       # Instruction pipeline diagram
                └── <NNNN>_<kernel_name>_vf_report.json  # VF performance analysis JSON report
```

> Note: the VF JSON filename is derived from the DB filename of the kernel (for example `0001_pure_vf.db` → `0001_pure_vf_vf_report.json`); a kernel without VF calls (such as a warmup kernel) does not generate this file.

## 3. JSON Data Structure

Top-level structure:

```json
{
  "version": "1.2",
  "kernel": { ... },      // Kernel metadata
  "vfs": [ ... ],         // VF definition list (grouped by function, exec IPC in ascending order)
  "timeline": [ ... ]     // Global VF instruction timeline
}
```

### 3.1 kernel

| Field | Description |
|------|------|
| `name` | Kernel name |
| `arch` | Architecture version |
| `frequency_ghz` | Running frequency |
| `active_cores` | Number of active cores |
| `exec_time_ns` | Execution time (nanoseconds) |
| `exec_time_ticks` | Execution time (ticks) |
| `total_instrs_executed` | Total number of executed instructions |
| `scalar_ipc_overall` | Overall scalar IPC |

### 3.2 vfs[]

Each VF definition contains:

| Field | Description |
|------|------|
| `id` | Global VF number (the index after sorting by exec IPC in ascending order) |
| `type` | `simd` (from VfIPC) / `simt` (from VfSimtIPC) |
| `function_pc` | Base address of the VF function body (multiple calls of the same function share this value) |
| `call_sites` | List of call-site PCs of all calls to this function |
| `executions` | Total number of calls |
| `timing.avg/min/max_cycles` | Cycle statistics across all execution instances |
| `timing.variance_ratio` | max/min ratio, reflecting execution fluctuation |
| `ipc.exec/ldst` | Execution / memory access IPC components |
| `ipc.scalar` or `ipc.branch` | simd has scalar, and simt has branch |
| `ipc.total` | Sum of all components (for reference) |
| `instr_profile.total_count` | Total number of vector instructions in the VF |
| `instr_profile.by_pipe[]` | Instruction statistics by pipe (pipe/count/pct/ticks) |

> VFs are grouped by **function entry PC**: when the compiler unrolls loops, the same VF function may have multiple call-site PCs, but they share the same function body code. The report merges these calls into a single VF entry.

### 3.3 timeline[]

The global VF instruction timeline, containing all vector instructions inside VFs and sorted by tick:

| Field | Description |
|------|------|
| `tick_start` / `tick_end` | Start and end ticks of instruction execution |
| `pc` | Instruction address |
| `name` | Instruction name (for example RV_VLD, RV_PLT) |
| `pipe` | Pipe it belongs to (RVECEX/RVECLD/RVECST/RVECLP/RVECSU) |
| `vf_call_pc` | Call-site PC of the VF call this instruction belongs to |
| `vf_function_pc` | Entry PC of the VF function this instruction belongs to |

---

## 4. Quick Analysis with jq

```bash
VF_JSON=./kernel_launch_0_vf_report.json
```

### 4.1 Viewing the Kernel Overview

```bash
jq '.kernel' $VF_JSON
```

### 4.2 Listing the exec IPC of All VF Functions (Worst First)

```bash
jq '.vfs[] | {id, type, function_pc, call_sites, executions, exec: .ipc.exec, ldst: .ipc.ldst}' $VF_JSON
```

Output:

```json
{"id":0,"type":"simd","function_pc":"0x304","call_sites":["0xb0","0xd8","0xfc"],"executions":3,"exec":0.942,"ldst":1.413}
{"id":1,"type":"simd","function_pc":"0x404","call_sites":["0x130","0x154","0x178"],"executions":3,"exec":1.428,"ldst":1.903}
{"id":2,"type":"simd","function_pc":"0x504","call_sites":["0x1c8","0x1ec","0x210"],"executions":3,"exec":1.544,"ldst":0.343}
```

### 4.3 Finding the VF with the Worst exec IPC

```bash
jq '.vfs[0] | {id, type, function_pc, ipc, instr_profile}' $VF_JSON
```

### 4.4 Viewing the Instruction Pipe Distribution of a VF

```bash
jq '.vfs[] | select(.id == 0) | .instr_profile.by_pipe[] | {pipe, pct, ticks}' $VF_JSON
```

### 4.5 Viewing Only VFs of One Execution Mode (Such as SIMT)

```bash
jq '.vfs[] | select(.type == "simt") | {id, function_pc, exec: .ipc.exec, branch: .ipc.branch}' $VF_JSON
```

### 4.6 Viewing the VF with the Largest Execution Fluctuation

```bash
jq '[.vfs[] | {id, function_pc, variance_ratio: .timing.variance_ratio}] | sort_by(-.variance_ratio) | .[0]' $VF_JSON
```

### 4.7 Viewing the Number of Timeline Instructions of a VF Function

```bash
jq '[.timeline[] | select(.vf_function_pc == "0x304")] | length' $VF_JSON
```

### 4.8 Viewing the Timeline of a Specific Call

```bash
jq '[.timeline[] | select(.vf_call_pc == "0xb0")] | .[0:5]' $VF_JSON
```

### 4.9 Counting Timeline Instructions by Pipe

```bash
jq '[.timeline[] | select(.vf_function_pc == "0x304")] | group_by(.pipe) | map({pipe: .[0].pipe, count: length})' $VF_JSON
```

---

## 5. Typical Analysis Workflow

1. `jq '.kernel.exec_time_ns'` — whether the overall duration meets expectations.
2. `jq '.vfs[0]'` — locate the VF function with the worst exec IPC.
3. Check `ipc.exec` / `ipc.ldst` — determine the compute power utilization and the memory access ratio.
4. Check `instr_profile.by_pipe` — understand the instruction composition.
5. Filter `timeline` by `vf_function_pc` — view the specific instruction execution timing.
6. Distinguish `type` (simd/simt) — analyze by execution mode separately.

> Global metrics such as multi-core balance, pipe utilization, critical paths, and bandwidth are not covered by `vf_report.json`. See the `summary.json` and `aicore_utilization.json` reports.
