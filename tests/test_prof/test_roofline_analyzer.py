# -*- coding: utf-8 -*-
# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Unit, parity, edge-case, and scaling tests for RooflineAnalyzer."""

import json
import time
import unittest
from collections import Counter, defaultdict
from types import SimpleNamespace
from unittest.mock import patch

from npusim.prof.src.backend.analyzers.roofline_analyzer import (
    RooflineAnalyzer,
    build_function_index,
    fetch_executed_instructions,
    lookup_function,
    parse_extend_params,
    resolve_vf_intervals,
)
from npusim.prof.src.backend.database import database_handler
from npusim.prof.src.common.biprof_context import biprof_ctx

_SCHEMA_SQL = """
CREATE TABLE ExecutedInstructions(
    ExecInstrId INTEGER PRIMARY KEY, SourceInstrAddr INTEGER,
    ExecInstrTickStart INTEGER, ExecInstrTickEnd INTEGER,
    ExecInstrName TEXT, ExecInstrParams TEXT, InstrTypeId INTEGER,
    ExecInstrCoreId INTEGER, CoreTypeId INTEGER, ExtendParams TEXT
);
CREATE TABLE Functions(
    FunctionAddr INTEGER NOT NULL, FunctionSize INTEGER NOT NULL, FunctionName TEXT NOT NULL
);
CREATE TABLE SourceInstructions(SourceInstrAddr INTEGER PRIMARY KEY, SourceInstrText TEXT);
CREATE TABLE KernelInfo(KernelInfoAttr TEXT, KernelInfoVal TEXT);
CREATE TABLE UbRwStatistics(
    ExecInstrId INTEGER NOT NULL, ProcessedBytes INTEGER NOT NULL, UbAccessType INTEGER NOT NULL
);
CREATE TABLE SIMTLdStProcessedBytes(ExecInstrId INTEGER NOT NULL, ProcessedBytes INTEGER NOT NULL);
CREATE TABLE VectorUtilizations(ExecInstrId INTEGER NOT NULL, ProcessedBytes INTEGER NOT NULL);
CREATE TABLE DmaMovProcessedBytes(ExecInstrId INTEGER NOT NULL, ProcessedBytes INTEGER NOT NULL);
CREATE TABLE FixpParams(
    ExecInstrId INTEGER NOT NULL, DstUBMask INTEGER, ProcessedBytes INTEGER NOT NULL
);
CREATE TABLE RooflineMetadata(
    AnalysisId INTEGER PRIMARY KEY CHECK (AnalysisId = 1), Architecture TEXT NOT NULL,
    FrequencyGHz REAL NOT NULL CHECK (FrequencyGHz > 0),
    ReferenceFrequencyGHz REAL NOT NULL CHECK (ReferenceFrequencyGHz > 0),
    ActiveCoreCount INTEGER NOT NULL, MaxCoreCount INTEGER NOT NULL,
    ActiveAicCount INTEGER NOT NULL, ActiveAivCount INTEGER NOT NULL
);
CREATE TABLE RooflinePoints(
    FunctionPC INTEGER NOT NULL, FunctionSize INTEGER NOT NULL, FunctionName TEXT NOT NULL,
    ExecutionMode TEXT NOT NULL, Unit TEXT NOT NULL, MemoryLevel TEXT NOT NULL,
    ExecutionCount INTEGER NOT NULL, DurationTicks INTEGER NOT NULL CHECK (DurationTicks > 0),
    FpOperations INTEGER NOT NULL CHECK (FpOperations >= 0),
    IntegerOperations INTEGER NOT NULL CHECK (IntegerOperations >= 0),
    TotalOperations INTEGER NOT NULL CHECK (
        TotalOperations = FpOperations + IntegerOperations AND TotalOperations > 0
    ),
    ProcessedBytes INTEGER NOT NULL CHECK (ProcessedBytes > 0),
    ArithmeticIntensity REAL NOT NULL, ThroughputGBs REAL NOT NULL, PerformanceGFlops REAL NOT NULL,
    PRIMARY KEY (FunctionPC, ExecutionMode, MemoryLevel)
);
CREATE TABLE RooflineComputePeaks(
    Unit TEXT NOT NULL, DataType TEXT NOT NULL, PeakGFlops REAL NOT NULL,
    PRIMARY KEY (Unit, DataType)
);
CREATE TABLE RooflineBandwidthPeaks(
    Unit TEXT NOT NULL, MemoryLevel TEXT NOT NULL, PeakGBs REAL NOT NULL,
    PRIMARY KEY (Unit, MemoryLevel)
);
"""


def _restore_biprof_ctx(old_ctx):
    biprof_ctx.__dict__.clear()
    biprof_ctx.__dict__.update(old_ctx)


def _simd_ep(elements, dtype="f16"):
    ep = {"instr_type": "RVECEX", "processed_elements": elements}
    if dtype:
        ep["dtype"] = dtype
    return ep


def _insert_instrs(entries):
    params = []
    for eid, pc, start, end, name, core_id, ctype, ep in entries:
        encoded = json.dumps(ep) if isinstance(ep, dict) else ep
        params.append((eid, pc, start, end, name, core_id, ctype, encoded))
    database_handler.executemany(
        "INSERT INTO ExecutedInstructions VALUES (?, ?, ?, ?, ?, '', 1, ?, ?, ?)",
        params,
    )


def _read_saved_points():
    saved = {}
    for row in database_handler.execute("SELECT * FROM RooflinePoints").fetchall():
        key = (row["FunctionPC"], row["ExecutionMode"], row["MemoryLevel"])
        saved[key] = (
            row["ExecutionCount"],
            row["DurationTicks"],
            row["TotalOperations"],
            row["ProcessedBytes"],
        )
    return saved


def _naive_vf_callees(rows, facts, mapped, scope, mode, win_start, win_end):
    """Linearly scan all rows to find callee function PCs inside one VF window."""
    prefix = "SIMT_" if mode == "SIMT" else "RV_"
    callees = set()
    for row in rows:
        eid = row["ExecInstrId"]
        func = mapped.get(eid)
        if func is None or (row["ExecInstrCoreId"], row["CoreTypeId"]) != scope:
            continue
        if facts.get(eid, {}).get("instr_type") not in ("RVECEX", "RVECLD", "RVECST"):
            continue
        if not row["ExecInstrName"].startswith(prefix):
            continue
        if win_start <= row["ExecInstrTickStart"] < win_end and row["ExecInstrTickEnd"] <= win_end:
            callees.add(func["pc"])
    return callees


def _resolve_scope_reference(rows, facts, mapped, scope, scoped_calls):
    scoped_calls.sort(key=lambda r: (r["ExecInstrTickEnd"], r["ExecInstrTickStart"], r["ExecInstrId"]))
    counts = Counter()
    intervals = defaultdict(list)
    invalid = set()
    ambiguous = 0
    prev_end = None
    for call in scoped_calls:
        raw_start = call["ExecInstrTickStart"]
        end = call["ExecInstrTickEnd"]
        win_start = raw_start if prev_end is None or raw_start > prev_end else prev_end
        prev_end = end
        mode = "SIMT" if call["ExecInstrName"] == "VF_SIMT" else "SIMD"
        callees = _naive_vf_callees(rows, facts, mapped, scope, mode, win_start, end)
        if len(callees) != 1:
            ambiguous += 1
            invalid.update((pc, mode) for pc in callees)
            continue
        key = (next(iter(callees)), mode)
        intervals[key].append((raw_start, end))
        counts[key] += 1
    return counts, intervals, invalid, ambiguous


def _reference_vf_intervals(rows, facts, mapped):
    """Naive O(C * N) per-scope reference for resolve_vf_intervals parity checks."""
    calls_by_scope = defaultdict(list)
    for row in rows:
        if row["ExecInstrName"] in ("VF", "VFI", "VF_SIMT"):
            calls_by_scope[(row["ExecInstrCoreId"], row["CoreTypeId"])].append(row)

    counts = Counter()
    intervals = defaultdict(list)
    invalid = set()
    ambiguous = 0
    for scope in sorted(calls_by_scope):
        s_counts, s_intervals, s_invalid, s_ambig = _resolve_scope_reference(
            rows, facts, mapped, scope, calls_by_scope[scope]
        )
        counts.update(s_counts)
        for key, spans in s_intervals.items():
            intervals[key].extend(spans)
        invalid.update(s_invalid)
        ambiguous += s_ambig
    return counts, intervals, invalid, ambiguous


_MIXED_MODE_FUNCTIONS = [
    (0x300, 0x80, "cube_fn"),
    (0x100, 0x80, "simd_fn"),
    (0x200, 0x80, "simt_fn"),
    (0x400, 0x80, "ambig_a"),
    (0x500, 0x80, "ambig_b"),
    (0x600, 0x80, "ambig_c"),
]


def _seed_mixed_mode_db():
    # Insert functions unsorted to exercise sorted bisect lookup.
    database_handler.executemany("INSERT INTO Functions VALUES (?, ?, ?)", _MIXED_MODE_FUNCTIONS)
    database_handler.execute("INSERT INTO SourceInstructions VALUES (260, 'RV_VADD.fp16 v0, v1, v2')")
    scalar = {"instr_type": "SCALAR"}
    simt_mem = {"instr_type": "RVECLD", "exec_mask": 0xF, "prdct_mask": 0xF, "access_btype": "f32"}
    simt_calc = {"instr_type": "RVECEX", "exec_mask": 0xF, "prdct_mask": 0xF}
    mmad_ep = {"core_type": "AIC", "m": 16, "n": 16, "k": 16, "matrix_c_dtype": "f32"}
    fixp_ep = {"core_type": "AIC", "instr_type": "FIXP", "src_mem": "L0C", "dst_mem": "OUT"}
    _insert_instrs(
        [
            # Queued overlapping SIMD VFs on AIV0; boundary [100, 200] included, start==end & overflow excluded.
            (1, 0x100, 100, 200, "VF", 0, 2, scalar),
            (2, 0x104, 100, 200, "RV_VADD", 0, 2, _simd_ep(64, dtype=None)),
            (3, 0x108, 120, 180, "RV_VLD", 0, 2, {"instr_type": "RVECLD"}),
            (4, 0x100, 150, 300, "VFI", 0, 2, scalar),
            (5, 0x104, 200, 250, "RV_VMULA", 0, 2, _simd_ep(32)),
            (6, 0x404, 300, 305, "RV_VADD", 0, 2, _simd_ep(16)),
            (7, 0x404, 290, 310, "RV_VADD", 0, 2, _simd_ep(16)),
            # SIMT VF on AIV1 and CUBE on AIC.
            (10, 0x200, 100, 220, "VF_SIMT", 0, 3, scalar),
            (11, 0x204, 110, 150, "SIMT_FFMA", 0, 3, simt_calc),
            (12, 0x208, 150, 180, "SIMT_LDS", 0, 3, simt_mem),
            (13, 0x20C, 180, 210, "SIMT_LDG", 0, 3, simt_mem),
            (20, 0x300, 50, 90, "MMAD", 0, 1, mmad_ep),
            (21, 0x304, 90, 150, "FIXP_MOV", 0, 1, fixp_ep),
            # Ambiguous VF spanning 3 functions (all 3 invalidated) + 1 unmapped PC.
            (30, 0x400, 400, 500, "VF", 0, 2, scalar),
            (31, 0x404, 410, 420, "RV_VADD", 0, 2, _simd_ep(8)),
            (32, 0x504, 430, 440, "RV_VADD", 0, 2, _simd_ep(8)),
            (33, 0x604, 450, 460, "RV_VADD", 0, 2, _simd_ep(8)),
            (34, 0x999, 10, 20, "RV_VADD", 0, 2, {"instr_type": "RVECEX"}),
        ]
    )
    database_handler.execute("INSERT INTO VectorUtilizations VALUES (3, 512)")
    database_handler.executemany("INSERT INTO UbRwStatistics VALUES (?, ?, ?)", [(12, 128, 1), (12, 999, 3)])
    database_handler.execute("INSERT INTO SIMTLdStProcessedBytes VALUES (13, 256)")
    database_handler.execute("INSERT INTO FixpParams VALUES (21, 3, 1024)")
    database_handler.commit()


def _seed_scaling_db(num_vfs, instrs_per_vf, num_funcs):
    database_handler.executemany(
        "INSERT INTO Functions VALUES (?, ?, ?)", [(i * 0x100, 0x80, "fn_%d" % i) for i in range(num_funcs)]
    )
    database_handler.executemany(
        "INSERT INTO SourceInstructions VALUES (?, ?)",
        [(i * 0x100 + 4, "RV_VADD.fp16 v0, v1, v2") for i in range(num_funcs)],
    )
    ep_vf = json.dumps({"instr_type": "SCALAR"})
    ep_calc = json.dumps({"instr_type": "RVECEX", "dtype": "fp16", "processed_elements": 128})
    ep_ld = json.dumps({"instr_type": "RVECLD", "processed_bytes": 256})

    rows = []
    eid = 1
    tick = 100
    for vf_idx in range(num_vfs):
        fn_pc = (vf_idx % num_funcs) * 0x100
        vf_start = tick
        vf_end = tick + (instrs_per_vf + 2) * 10
        rows.append((eid, fn_pc, vf_start, vf_end, "VF", "", 1, 0, 2, ep_vf))
        eid += 1
        for k in range(instrs_per_vf):
            t0 = vf_start + (k + 1) * 10
            is_calc = k % 2 == 0
            pc_off = 4 if is_calc else 8
            opcode = "RV_VADD" if is_calc else "RV_VLD"
            ep_str = ep_calc if is_calc else ep_ld
            rows.append((eid, fn_pc + pc_off, t0, t0 + 8, opcode, "", 2 if is_calc else 3, 0, 2, ep_str))
            eid += 1
        tick = vf_end + 5

    database_handler.execute("DROP TABLE VectorUtilizations")
    database_handler.executemany("INSERT INTO ExecutedInstructions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    database_handler.commit()
    return len(rows)


class RooflineAnalyzerTests(unittest.TestCase):
    def setUp(self):
        old_ctx = dict(biprof_ctx.__dict__)
        self.addCleanup(_restore_biprof_ctx, old_ctx)
        biprof_ctx.init(SimpleNamespace(core_id="all", memory_utilization=False))
        database_handler.disconnect()
        database_handler.connect(":memory:")
        self.addCleanup(database_handler.disconnect)
        database_handler.execute_script(_SCHEMA_SQL)
        database_handler.execute("INSERT INTO KernelInfo VALUES ('frequency_ghz', '1.65')")
        self.analyzer = RooflineAnalyzer()

    def test_vf_intervals_parity_with_reference(self):
        _seed_mixed_mode_db()
        rows = fetch_executed_instructions([0])
        facts = {}
        for row in rows:
            facts[row["ExecInstrId"]] = parse_extend_params(row["ExtendParams"])
        func_rows = database_handler.execute(
            "SELECT FunctionAddr, FunctionSize, FunctionName FROM Functions"
        ).fetchall()
        funcs = []
        for row in func_rows:
            funcs.append({"pc": row["FunctionAddr"], "size": row["FunctionSize"], "name": row["FunctionName"]})
        mapped = {}
        for row in rows:
            func = lookup_function(row["SourceInstrAddr"], funcs)
            if func is not None:
                mapped[row["ExecInstrId"]] = func

        ref_result = _reference_vf_intervals(rows, facts, mapped)
        opt_result = resolve_vf_intervals(rows, facts, mapped)
        self.assertEqual(opt_result, ref_result)
        self.assertEqual(opt_result[2], {(0x400, "SIMD"), (0x500, "SIMD"), (0x600, "SIMD")})

    def test_process_persists_all_modes_and_is_idempotent(self):
        _seed_mixed_mode_db()
        self.analyzer.process()
        self.analyzer.process()
        self.assertEqual(
            _read_saved_points(),
            {
                (0x100, "SIMD", "SIMD-UB"): (2, 250, 128, 512),
                (0x200, "SIMT", "SIMT-UB"): (1, 120, 8, 128),
                (0x200, "SIMT", "SIMT-OUT"): (1, 120, 8, 256),
                (0x300, "CUBE", "CUBE-L0"): (1, 100, 2 * 16 * 16 * 16, 1024),
                (0x300, "CUBE", "CUBE-OUT"): (1, 100, 2 * 16 * 16 * 16, 512),
            },
        )
        meta = dict(database_handler.execute("SELECT * FROM RooflineMetadata").fetchone())
        self.assertEqual((meta["ActiveCoreCount"], meta["ActiveAicCount"], meta["ActiveAivCount"]), (1, 1, 2))
        self.assertEqual(self.analyzer.diagnostics["unmapped_pc"], 1)

    def test_function_index_handles_unsorted_zero_size_and_overlapping_ranges(self):
        funcs = [
            {"pc": 0x300, "size": 0x40, "name": "fn_c"},
            {"pc": 0x100, "size": 0x40, "name": "fn_a"},
            {"pc": 0x110, "size": 0, "name": "zero_alias"},
            {"pc": 0x200, "size": 0x20, "name": "fn_b"},
        ]
        idx = build_function_index(funcs)
        self.assertFalse(idx[4])
        for pc in (0x0FF, 0x100, 0x110, 0x13F, 0x140, 0x1FF, 0x200, 0x21F, 0x220, 0x300, 0x33F, 0x340):
            self.assertEqual(lookup_function(pc, funcs, idx), lookup_function(pc, funcs))

        overlapping = [
            {"pc": 0x100, "size": 0x100, "name": "outer"},
            {"pc": 0x120, "size": 0x20, "name": "inner"},
            {"pc": 0x180, "size": 0x80, "name": "tail"},
        ]
        ov_idx = build_function_index(overlapping)
        self.assertTrue(ov_idx[4])
        for pc in (0x0FF, 0x100, 0x120, 0x130, 0x150, 0x180, 0x1FF, 0x200, 0x210):
            self.assertEqual(lookup_function(pc, overlapping, ov_idx), lookup_function(pc, overlapping))

        # Same-PC zero-size alias (before or after) and same-PC overlapping functions must match linear scan.
        same_pc_with_zero = [
            {"pc": 0x100, "size": 0, "name": "alias_before"},
            {"pc": 0x100, "size": 0x40, "name": "real_fn"},
            {"pc": 0x100, "size": 0, "name": "alias_after"},
        ]
        sp_idx = build_function_index(same_pc_with_zero)
        self.assertFalse(sp_idx[4])
        for pc in (0x0FF, 0x100, 0x120, 0x13F, 0x140):
            self.assertEqual(lookup_function(pc, same_pc_with_zero, sp_idx), lookup_function(pc, same_pc_with_zero))

        same_pc_overlap = [
            {"pc": 0x100, "size": 0x20, "name": "first_fn"},
            {"pc": 0x100, "size": 0x40, "name": "second_fn"},
        ]
        spo_idx = build_function_index(same_pc_overlap)
        self.assertTrue(spo_idx[4])
        for pc in (0x0FF, 0x100, 0x11F, 0x120, 0x13F, 0x140):
            self.assertEqual(lookup_function(pc, same_pc_overlap, spo_idx), lookup_function(pc, same_pc_overlap))

    def test_malformed_null_and_empty_extend_params_do_not_crash(self):
        database_handler.execute("INSERT INTO Functions VALUES (?, ?, ?)", (0x100, 0x80, "fn_a"))
        entries = [
            (1, 0x100, 10, 50, "VF", 0, 2, {"instr_type": "SCALAR"}),
            (2, 0x104, 15, 25, "RV_VADD", 0, 2, _simd_ep(64)),
            (3, 0x108, 25, 35, "RV_VLD", 0, 2, {"instr_type": "RVECLD"}),
        ]
        for offset, bad_ep in enumerate((None, "", "   ", "{bad json", "[1, 2, 3]", "42", "null"), start=4):
            entries.append((offset, 0x10C, 30 + offset, 31 + offset, "NOP", 0, 2, bad_ep))
        _insert_instrs(entries)
        database_handler.execute("INSERT INTO VectorUtilizations VALUES (3, 256)")
        database_handler.commit()

        self.analyzer.process()
        saved = _read_saved_points()
        self.assertEqual(saved, {(0x100, "SIMD", "SIMD-UB"): (1, 40, 64, 256)})
        self.assertEqual(self.analyzer.diagnostics["malformed_extend_params"], 4)
        original = {"instr_type": "RVECEX", "processed_elements": 64}
        copied = parse_extend_params(original)
        self.assertEqual(copied, original)
        self.assertIsNot(copied, original)
        copied["processed_elements"] = 999
        self.assertEqual(original["processed_elements"], 64)

    def test_sql_core_filtering_and_explicit_column_projection(self):
        database_handler.executemany(
            "INSERT INTO Functions VALUES (?, ?, ?)", [(0x100, 0x80, "core0_fn"), (0x200, 0x80, "core1_fn")]
        )
        # Core 0 rows must not be fetched when core_id == "1".
        _insert_instrs(
            [
                (1, 0x100, 10, 50, "VF", 0, 2, "{unfetched malformed}"),
                (2, 0x104, 15, 25, "RV_VADD", 0, 2, _simd_ep(64)),
                (3, 0x200, 10, 50, "VF", 1, 2, {"instr_type": "SCALAR"}),
                (4, 0x204, 15, 25, "RV_VADD", 1, 2, _simd_ep(32)),
                (5, 0x208, 25, 35, "RV_VLD", 1, 2, {"instr_type": "RVECLD"}),
            ]
        )
        database_handler.execute("INSERT INTO VectorUtilizations VALUES (5, 128)")
        database_handler.commit()

        biprof_ctx.init(SimpleNamespace(core_id="1", memory_utilization=False))
        executed_queries = []
        orig_execute = database_handler.execute

        def spy_execute(query, params=()):
            executed_queries.append((query, params))
            return orig_execute(query, params)

        with patch.object(database_handler, "execute", side_effect=spy_execute):
            self.analyzer.process()

        saved_rows = database_handler.execute("SELECT FunctionName FROM RooflinePoints").fetchall()
        self.assertEqual([r["FunctionName"] for r in saved_rows], ["core1_fn"])
        self.assertEqual(self.analyzer.diagnostics["malformed_extend_params"], 0)
        ei_queries = [q for q, _ in executed_queries if "FROM ExecutedInstructions" in q and "DISTINCT" not in q]
        self.assertEqual(len(ei_queries), 1)
        self.assertNotIn("SELECT *", ei_queries[0])
        self.assertIn("WHERE ExecInstrCoreId IN (?)", ei_queries[0])

        with patch(
            "npusim.prof.src.backend.analyzers.roofline_analyzer.BackendDBManager.get_active_cores", return_value=[]
        ):
            self.analyzer.process()
        self.assertEqual(_read_saved_points(), {})
        empty_meta = dict(database_handler.execute("SELECT * FROM RooflineMetadata").fetchone())
        self.assertEqual(empty_meta["ActiveCoreCount"], 0)

    def test_scaling_1000_vf_20000_instructions_is_fast_and_exact(self):
        num_vfs, instrs_per_vf, num_funcs = 1000, 19, 200
        total_rows = _seed_scaling_db(num_vfs, instrs_per_vf, num_funcs)

        rows = fetch_executed_instructions([0])
        facts = {row["ExecInstrId"]: parse_extend_params(row["ExtendParams"]) for row in rows}
        func_rows = database_handler.execute(
            "SELECT FunctionAddr, FunctionSize, FunctionName FROM Functions"
        ).fetchall()
        funcs = [{"pc": r["FunctionAddr"], "size": r["FunctionSize"], "name": r["FunctionName"]} for r in func_rows]
        func_index = build_function_index(funcs)
        mapped = {row["ExecInstrId"]: lookup_function(row["SourceInstrAddr"], funcs, func_index) for row in rows}
        sample_rows = rows[:6000]

        t_ref = time.perf_counter()
        ref_res = _reference_vf_intervals(sample_rows, facts, mapped)
        ref_elapsed = time.perf_counter() - t_ref

        t_opt = time.perf_counter()
        opt_res = resolve_vf_intervals(sample_rows, facts, mapped)
        opt_elapsed = time.perf_counter() - t_opt

        self.assertEqual(opt_res, ref_res)
        self.assertLess(opt_elapsed, ref_elapsed, msg="Expected indexed VF resolution faster than quadratic scan")

        self.analyzer.process()

        points = database_handler.execute("SELECT * FROM RooflinePoints").fetchall()
        self.assertEqual((total_rows, len(points)), (20000, num_funcs))
        vfs_per_func = num_vfs // num_funcs
        expected = (
            vfs_per_func,
            vfs_per_func * (instrs_per_vf + 2) * 10,
            vfs_per_func * ((instrs_per_vf + 1) // 2) * 128,
            vfs_per_func * (instrs_per_vf // 2) * 256,
        )
        for point in points:
            actual = (
                point["ExecutionCount"],
                point["DurationTicks"],
                point["FpOperations"],
                point["ProcessedBytes"],
            )
            self.assertEqual(actual, expected)

    def test_null_ub_processed_bytes_is_ignored_without_error(self):
        database_handler.execute("DROP TABLE UbRwStatistics")
        database_handler.execute(
            "CREATE TABLE UbRwStatistics (ExecInstrId INTEGER, ProcessedBytes INTEGER, UbAccessType INTEGER)"
        )
        database_handler.execute("INSERT INTO Functions VALUES (?, ?, ?)", (0x200, 0x80, "fn_simt"))
        simt_calc = {"instr_type": "RVECEX", "exec_mask": 0xF, "prdct_mask": 0xF}
        simt_mem = {"instr_type": "RVECLD", "exec_mask": 0xF, "prdct_mask": 0xF, "access_btype": "f32"}
        _insert_instrs(
            [
                (1, 0x200, 10, 50, "VF_SIMT", 0, 3, {"instr_type": "SCALAR"}),
                (2, 0x204, 15, 25, "SIMT_FFMA", 0, 3, simt_calc),
                (3, 0x208, 25, 35, "SIMT_LDS", 0, 3, simt_mem),
            ]
        )
        database_handler.execute("INSERT INTO UbRwStatistics VALUES (3, NULL, 1)")
        database_handler.execute("INSERT INTO UbRwStatistics VALUES (3, 64, 1)")
        database_handler.commit()

        self.analyzer.process()
        saved = _read_saved_points()
        self.assertEqual(saved, {(0x200, "SIMT", "SIMT-UB"): (1, 40, 8, 64)})


if __name__ == "__main__":
    unittest.main()
