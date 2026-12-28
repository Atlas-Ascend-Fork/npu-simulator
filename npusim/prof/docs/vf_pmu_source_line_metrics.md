# VF PMU → `SourceLineMetrics` VFCALL mapping

This document describes how `VfPMUAnalyzer` maps SIMD vector-function PMU
counters to per-source-line metrics exposed by `SourceLineMetrics`.

## 1. Output contract

`SourceLineMetrics` exposes four optional integer columns:

| Column | Meaning |
|---|---|
| `VfCallRetired` | Raw `retired` Vector L1 slot count for VF calls attributed to the line |
| `VfCallFrontendBound` | Raw `frontend_bound` Vector L1 slot count |
| `VfCallBackendVecBound` | Raw `backend_vec_bound` Vector L1 slot count |
| `VfCallBackendAsuBound` | Raw `backend_asu_bound` Vector L1 slot count |

The values are stored in `VfPMUSourceLineMetrics`:

```sql
CREATE TABLE VfPMUSourceLineMetrics(
    SourceFileId INTEGER NOT NULL,
    DebugInfoLineNum INTEGER NOT NULL,
    VfCallRetired INTEGER,
    VfCallFrontendBound INTEGER,
    VfCallBackendVecBound INTEGER,
    VfCallBackendAsuBound INTEGER,
    PRIMARY KEY (SourceFileId, DebugInfoLineNum)
);
```

`SourceLineMetrics` joins this table on `(FileId, LineNum)`:

```sql
LEFT JOIN VfPMUSourceLineMetrics AS VfSourceLine
ON  VfSourceLine.SourceFileId = DebugInfo.SourceFileId
AND VfSourceLine.DebugInfoLineNum = DebugInfo.DebugInfoLineNum
```

Lines without a row keep `NULL` in these columns. The four values are attached
to the source line of the **`VF`/`VFI` call instruction** itself.

## 2. Step 1: Link PMU VF samples to executed VF/VFI calls

`VfPMUSummary` identifies a PMU sample by `(CoreId, CoreTypeId, VfId)`.
`ExecutedInstructions` identifies an executed call by `ExecInstrId`.
`VfPMUExecInstructions` stores the link:

```sql
CREATE TABLE VfPMUExecInstructions(
    ExecInstrId INTEGER PRIMARY KEY,
    VfId INTEGER NOT NULL,
    FOREIGN KEY (ExecInstrId) REFERENCES ExecutedInstructions (ExecInstrId)
);
```

`save_vf_exec_instructions()` matches uniquely:

- PMU side: `VfPMUSummary(CoreId, CoreTypeId, VfId, VfSystemTicks)`;
- call side: `ExecutedInstructions` with `ExecInstrName IN ('VF', 'VFI')` on
  the same `(CoreId, CoreTypeId)`, matched by
  `VfSystemTicks == ExecInstrTickEnd`;
- ambiguity guard: `(CoreId, CoreTypeId, VfId)` appears once in
  `VfPMUSummary`, `(CoreId, CoreTypeId, VfSystemTicks)` appears once in
  `VfPMUSummary`, and `(ExecInstrCoreId, CoreTypeId, ExecInstrTickEnd)`
  appears once among `VF`/`VFI` calls.

`VF_SIMT` is excluded: current PMU data records SIMD VF calls, not `VF_SIMT`.
Unmatched or ambiguous samples produce no mapping rows. Each analyzer run
deletes and rebuilds `VfPMUExecInstructions`.

## 3. Step 2: Compute the four raw integer L1 counts per VF

The analyzer reads `VfPMUDeltasViewPerVf` once per run. The view subtracts
successive cumulative snapshots in `VfId` order for each core, subcore and
metric, using zero as the baseline for the first snapshot. Both the synthetic
metrics and the source-line counts use these same deltas. Only the synthetic
evaluator receives floating-point inputs; the line counts use integer deltas
throughout, with missing counters treated as zero.

For a VF with key
`(CoreId, CoreTypeId, VfId)`, the four raw L1 counts are integer combinations
of these PMU counters (`IDU_WIDTH = 6` from `metrics.py`):

```text
retired       = c_slot_idu_disp_total
frontend      = max(0, c_slot_idu_not_disp.fe_bound - c_cycle_send_stall × 6)
backend_vec   = c_slot_idu_not_disp.vec_stall
                + c_slot_idu_not_disp.fe_bound - frontend
backend_asu   = c_slot_idu_not_disp.asu_busy
```

All inputs are integers, so the four results are integers.

These are the raw counterparts of the normalized synthetic L1 roots:

| Synthetic counter | Raw count |
|---|---|
| `syn_c_retired` | `c_slot_idu_disp_total` |
| `syn_c_frontend_bound` | `max(0, c_slot_idu_not_disp.fe_bound - c_cycle_send_stall × 6)` |
| `syn_c_backend_vec_bound` | `c_slot_idu_not_disp.vec_stall + c_slot_idu_not_disp.fe_bound - frontend` |
| `syn_c_backend_asu_bound` | `c_slot_idu_not_disp.asu_busy` |

Their sum is approximately the VF call's issue-slot budget
`syn_c_optimal = c_cycle_rvec_busy × IDU_WIDTH`.

Semantically:

- **retired**: slots used by dispatched/retired useful vector instructions;
- **frontend_bound**: slots lost waiting on frontend instruction supply
  (fetch/icache/vloop/IDU frontend, after removing SEND stall);
- **backend_vec_bound**: slots lost on vector backend stalls/resources;
- **backend_asu_bound**: slots lost waiting on the ASU (scalar address /
  load-store / memory-barrier) side.

## 4. Step 3: Map each VF call to its source line and sum

For every row in `VfPMUExecInstructions`:

1. Join `ExecutedInstructions` on `ExecInstrId` — this is the executed
   `VF`/`VFI` instruction.
2. Resolve its source line:
   `ExecutedInstructions.SourceInstrAddr → SourceInstructions.DebugInfoId →
   DebugInfo.SourceFileId + DebugInfo.DebugInfoLineNum`.
3. Look up the four raw counts for `(ExecInstrCoreId, CoreTypeId, VfId)`.
4. Add the four counts to the accumulator for `(SourceFileId, LineNum)`.

After all mapped calls are processed, write the accumulated integer sums to
`VfPMUSourceLineMetrics` (only rows where at least one value is positive).

In short:

```text
VfPMUSummary(CoreId, CoreTypeId, VfId, VfSystemTicks)
        │ unique `VfSystemTicks == ExecInstrTickEnd`
        ▼
VfPMUExecInstructions(ExecInstrId, VfId)
        │ ExecutedInstructions.ExecInstrId
        ▼
VF/VFI call instruction: SourceInstrAddr
        │ SourceInstructions → DebugInfo
        ▼
(SourceFileId, DebugInfoLineNum)
        │ sum raw L1 counts over all VF/VFI executions on that line
        ▼
VfPMUSourceLineMetrics → SourceLineMetrics.VfCall*
```

If several VF/VFI calls map to the same source line (for example, several
cores or a loop), their raw counts are summed for that line. As with
`SourceLineMetrics`, the address lookup assumes launch-relative PCs are
unambiguous across sections. A call without a source file and a positive
line number contributes no line metric, but retains its execution mapping.

## 5. Example

One VF call on core `(0, 2)` has raw PMU deltas:

```text
c_slot_idu_disp_total        = 120
c_slot_idu_not_disp.fe_bound = 100
c_cycle_send_stall           = 5
c_slot_idu_not_disp.vec_stall = 40
c_slot_idu_not_disp.asu_busy  = 30
```

With `IDU_WIDTH = 6`:

```text
frontend    = max(0, 100 - 5×6) = 70
backend_vec = 40 + 100 - 70     = 70
retired     = 120
backend_asu = 30
```

The `VF` instruction source line receives `120 / 70 / 70 / 30` in
`VfPMUSourceLineMetrics` (and therefore in `SourceLineMetrics`).

## 6. Mixed `VF` + `VF_SIMT` recordings

- Only `VF`/`VFI` calls are linked in `VfPMUExecInstructions`; `VF_SIMT` has no
  PMU mapping and contributes no `VfCall*` values.
- Because the mapping is attached to the `VF`/`VFI` call instruction's own
  source line, no body-instruction attribution, time windows, or `SIMT_*`
  filtering are needed.
- The VF/VFI call line is typically scalar call-site code (for example the
  `VecBinaryScalarLevel2VFImpl(...)` call in a header), while the vector body
  instructions and their source lines are unrelated to this mapping.

## 7. Related files

- `npusim/prof/src/backend/analyzers/vf_pmu/storage.py` — mapping implementation;
- `npusim/prof/src/sql/analysis.sql` — `VfPMUExecInstructions`,
  `VfPMUSourceLineMetrics` DDL;
- `npusim/prof/src/sql/bridge.sql` — `SourceLineMetrics` view join;
- `tests/test_prof/test_vf_pmu_linkage.py` — mapping and per-line tests;
- `npusim/prof/docs/source_assembly_data_format.md` — consumer contract.
