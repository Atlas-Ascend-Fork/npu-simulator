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

"""PMU identity mapping through the regular VF PMU analyzer."""

from pathlib import Path
from unittest.mock import patch

import pytest

from npusim.prof.src.backend.analyzers.vf_pmu import storage
from npusim.prof.src.backend.analyzers.vf_pmu.vf_pmu_analyzer import VfPMUAnalyzer
from npusim.prof.src.backend.database import database_handler


@pytest.fixture
def db(tmp_path):
    database_handler.connect(str(tmp_path / "vf.db"))
    database_handler.execute_script("""
        CREATE TABLE ExecutedInstructions(
            ExecInstrId INTEGER PRIMARY KEY, ExecInstrCoreId INTEGER, CoreTypeId INTEGER,
            ExecInstrTickStart INTEGER, ExecInstrTickEnd INTEGER, ExecInstrName TEXT,
            SourceInstrAddr INTEGER, ExecInstrVfClass INTEGER, ExecInstrVfSimtClass INTEGER
        );
        CREATE TABLE VfPMUSummary(
            CoreId INTEGER, CoreTypeId INTEGER, VfId INTEGER, VfSystemTicks INTEGER
        );
        CREATE TABLE VfPMUMetrics(MetricId INTEGER, MetricName TEXT);
        CREATE TABLE VfPMUValues(
            CoreId INTEGER, CoreTypeId INTEGER, VfId INTEGER, MetricId INTEGER, MetricValue INTEGER NOT NULL
        );
        CREATE TABLE KernelInfo(KernelInfoAttr TEXT, KernelInfoVal TEXT);
        CREATE TABLE UbBankConflictsCross(
            ExecInstrId INTEGER, ConflictCount INTEGER, ConflictInstrs TEXT
        );
    """)
    sql = Path(__file__).resolve().parents[2] / "npusim/prof/src/sql"
    for filename in ("bridge.sql", "analysis.sql"):
        database_handler.execute_script((sql / filename).read_text())
    try:
        yield database_handler
    finally:
        database_handler.disconnect()


def mappings(db):
    result = []
    rows = db.execute("""
        SELECT e.ExecInstrCoreId, e.CoreTypeId, m.VfId, m.ExecInstrId
        FROM VfPMUExecInstructions AS m
        JOIN ExecutedInstructions AS e USING (ExecInstrId)
        ORDER BY e.ExecInstrCoreId, e.CoreTypeId, m.VfId
    """)
    for row in rows:
        result.append(tuple(row))
    return result


def test_multicore_subcores_and_repeated_calls(db):
    # Shared IDs and completion ticks are independent across hardware lanes.
    calls = [
        (2**48 + 1, 0, 2, 10, 30, "VF"),
        (2**48 + 2, 0, 2, 20, 50, "VFI"),
        (2**48 + 3, 0, 3, 10, 30, "VF"),
        (2**48 + 4, 16, 2, 10, 30, "VF"),
    ]
    db.executemany("INSERT INTO ExecutedInstructions VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, NULL)", calls)
    db.executemany(
        "INSERT INTO VfPMUSummary VALUES (?, ?, ?, ?)",
        [(0, 2, 3, 30), (0, 2, 7, 50), (0, 3, 3, 30), (16, 2, 3, 30)],
    )
    VfPMUAnalyzer().process()
    assert [row["name"] for row in db.execute("PRAGMA table_info(VfPMUExecInstructions)")] == ["ExecInstrId", "VfId"]
    assert db.count_rows("VfPMUExecInstructions") == 4
    assert mappings(db) == [
        (0, 2, 3, 2**48 + 1),
        (0, 2, 7, 2**48 + 2),
        (0, 3, 3, 2**48 + 3),
        (16, 2, 3, 2**48 + 4),
    ]


@pytest.mark.parametrize(
    "samples,calls",
    [
        ([(0, 2, 3, 30)], []),
        ([], [(1, 0, 2, 10, 30, "VF")]),
        ([(0, 2, 3, 30)], [(1, 0, 2, 10, 30, "VF_SIMT")]),
        ([(0, 2, 3, 30)], [(1, 0, 2, 10, 31, "VF")]),
        ([(0, 2, 3, 30), (0, 2, 4, 30)], [(1, 0, 2, 10, 30, "VF")]),
        ([(0, 2, 3, 30), (0, 2, 3, 40)], [(1, 0, 2, 10, 30, "VF")]),
        ([(0, 2, 3, 30)] * 2, [(1, 0, 2, 10, 30, "VF")]),
        ([(0, 2, 3, 30)], [(1, 0, 2, 10, 30, "VF"), (2, 0, 2, 20, 30, "VFI")]),
    ],
)
def test_missing_or_ambiguous_matches(db, samples, calls):
    db.executemany("INSERT INTO VfPMUSummary VALUES (?, ?, ?, ?)", samples)
    db.executemany("INSERT INTO ExecutedInstructions VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, NULL)", calls)
    VfPMUAnalyzer().process()
    assert mappings(db) == []


def test_rerun_replaces_stale_mapping(db):
    db.execute("INSERT INTO VfPMUSummary VALUES (0, 2, 3, 30)")
    db.execute("INSERT INTO ExecutedInstructions VALUES (1, 0, 2, 10, 30, 'VF', NULL, NULL, NULL)")
    analyzer = VfPMUAnalyzer()
    analyzer.process()
    analyzer.process()
    assert mappings(db) == [(0, 2, 3, 1)]
    db.execute("DELETE FROM VfPMUSummary")
    analyzer.process()
    assert mappings(db) == []


def _insert_raw_metrics(db):
    db.executemany(
        "INSERT INTO VfPMUMetrics VALUES (?, ?)",
        [
            (1, "c_slot_idu_disp_total"),
            (2, "c_slot_idu_not_disp.fe_bound"),
            (3, "c_cycle_send_stall"),
            (4, "c_slot_idu_not_disp.vec_stall"),
            (5, "c_slot_idu_not_disp.asu_busy"),
        ],
    )


def _seed_source_line_metrics(db):
    db.execute("INSERT INTO KernelInfo VALUES ('instrs_time_sum', '100')")
    db.execute("INSERT INTO VfPMUSummary VALUES (0, 2, 3, 30)")
    db.executemany(
        """INSERT INTO ExecutedInstructions
           (ExecInstrId, ExecInstrCoreId, CoreTypeId, ExecInstrTickStart,
            ExecInstrTickEnd, ExecInstrName, SourceInstrAddr,
            ExecInstrVfClass, ExecInstrVfSimtClass)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (1, 0, 2, 10, 30, "VF", 1000, None, None),
            (10, 0, 2, 12, 15, "RV_VADD", 100, 2, 2),
            (11, 0, 2, 20, 21, "RV_VLD", 104, 3, 3),
        ],
    )
    db.executemany(
        "INSERT INTO SourceInstructions VALUES (1, ?, '', ?, ?, NULL)",
        [(1000, "VF", 3), (100, "RV_VADD", 1), (104, "RV_VLD", 2)],
    )
    db.executemany(
        "INSERT INTO DebugInfo (DebugInfoId, SourceFileId, DebugInfoLineNum) VALUES (?, 7, ?)",
        [(1, 21), (2, 22), (3, 20)],
    )
    _insert_raw_metrics(db)
    db.executemany(
        "INSERT INTO VfPMUValues VALUES (0, 2, 3, ?, ?)",
        [(1, 120), (2, 100), (3, 5), (4, 40), (5, 30)],
    )


def _source_line_metric_rows(db):
    result = {}
    rows = db.execute("""
        SELECT FileId, LineNum, VfCallRetired, VfCallFrontendBound,
               VfCallBackendVecBound, VfCallBackendAsuBound
        FROM SourceLineMetrics
        WHERE FileId = 7
    """)
    for row in rows:
        result[row["LineNum"]] = row
    return result


def test_source_line_metrics_attributes_raw_l1_to_vf_call_line(db):
    _seed_source_line_metrics(db)
    VfPMUAnalyzer().process()
    rows = _source_line_metric_rows(db)
    assert rows[20]["FileId"] == 7
    assert rows[20]["VfCallRetired"] == 120
    assert rows[20]["VfCallFrontendBound"] == 70
    assert rows[20]["VfCallBackendVecBound"] == 70
    assert rows[20]["VfCallBackendAsuBound"] == 30
    assert rows[21]["VfCallRetired"] is None
    assert rows[22]["VfCallRetired"] is None
    assert isinstance(rows[20]["VfCallRetired"], int)
    types = [row["type"] for row in db.execute("PRAGMA table_info(VfPMUSourceLineMetrics)")]
    assert types[2:] == ["INTEGER", "INTEGER", "INTEGER", "INTEGER"]
    db.execute("DELETE FROM VfPMUSummary")
    db.execute("DELETE FROM VfPMUValues")
    VfPMUAnalyzer().process()
    assert mappings(db) == []
    assert db.count_rows("VfPMUSourceLineMetrics") == 0


def test_vf_deltas_are_shared_by_synthetic_and_line_metrics(db):
    _seed_source_line_metrics(db)
    db.execute("INSERT INTO VfPMUMetrics VALUES (6, 'c_cycle_rvec_busy')")
    db.execute("INSERT INTO VfPMUValues VALUES (0, 2, 3, 6, 50)")
    with patch.object(storage, "fetch_all_vf_deltas", wraps=storage.fetch_all_vf_deltas) as fetch:
        VfPMUAnalyzer().process()
    fetch.assert_called_once_with()
    retired = db.execute("SELECT SynthValue FROM VfPMUSynthViewPerVf WHERE SynthName = 'syn_c_retired'").fetchone()
    assert retired["SynthValue"] == pytest.approx(120 / 300)
    assert _source_line_metric_rows(db)[20]["VfCallRetired"] == 120


def test_vf_line_counts_preserve_integers_above_float_precision(db):
    _seed_source_line_metrics(db)
    count = 2**53 + 1
    db.execute("UPDATE VfPMUValues SET MetricValue = ? WHERE MetricId IN (1, 2, 4, 5)", (count,))
    VfPMUAnalyzer().process()
    row = _source_line_metric_rows(db)[20]
    assert row["VfCallRetired"] == count
    assert row["VfCallFrontendBound"] == count - 30
    assert row["VfCallBackendVecBound"] == count + 30
    assert row["VfCallBackendAsuBound"] == count


def test_multiple_vf_calls_on_same_line_sum_raw_counts(db):
    _seed_source_line_metrics(db)
    db.execute("INSERT INTO VfPMUSummary VALUES (0, 2, 4, 50)")
    db.execute("INSERT INTO ExecutedInstructions VALUES (2, 0, 2, 35, 50, 'VF', 1000, NULL, NULL)")
    db.executemany(
        "INSERT INTO VfPMUValues VALUES (0, 2, 4, ?, ?)",
        [(1, 130), (2, 100), (3, 5), (4, 40), (5, 30)],
    )
    VfPMUAnalyzer().process()
    rows = _source_line_metric_rows(db)
    assert rows[20]["VfCallRetired"] == 130
    assert rows[20]["VfCallFrontendBound"] == 70
    assert rows[20]["VfCallBackendVecBound"] == 70
    assert rows[20]["VfCallBackendAsuBound"] == 30


def _seed_mixed_vf_simt(db):
    db.execute("INSERT INTO KernelInfo VALUES ('instrs_time_sum', '100')")
    db.execute("INSERT INTO VfPMUSummary VALUES (0, 2, 3, 50)")
    db.executemany(
        """INSERT INTO ExecutedInstructions
           (ExecInstrId, ExecInstrCoreId, CoreTypeId, ExecInstrTickStart,
            ExecInstrTickEnd, ExecInstrName, SourceInstrAddr,
            ExecInstrVfClass, ExecInstrVfSimtClass)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (1, 0, 2, 10, 30, "VF_SIMT", 900, None, None),
            (2, 0, 2, 35, 50, "VF", 1000, None, None),
            (10, 0, 2, 12, 20, "SIMT_LDS", 100, 2, 2),
        ],
    )
    db.executemany(
        "INSERT INTO SourceInstructions VALUES (1, ?, '', ?, ?, NULL)",
        [(100, "SIMT_LDS", 1), (1000, "VF", 2)],
    )
    db.executemany(
        "INSERT INTO DebugInfo (DebugInfoId, SourceFileId, DebugInfoLineNum) VALUES (?, 7, ?)",
        [(1, 20), (2, 21)],
    )
    _insert_raw_metrics(db)
    db.execute("INSERT INTO VfPMUValues VALUES (0, 2, 3, 1, 40)")


def test_mixed_vf_simt_keeps_only_simd_mapping_and_call_line(db):
    _seed_mixed_vf_simt(db)
    VfPMUAnalyzer().process()
    assert mappings(db) == [(0, 2, 3, 2)]
    rows = _source_line_metric_rows(db)
    assert rows[20]["VfCallRetired"] is None
    assert rows[21]["VfCallRetired"] == 40
