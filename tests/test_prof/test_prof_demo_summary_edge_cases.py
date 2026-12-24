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

"""Edge-case regression tests for prof_demo SummaryReporter."""

from pathlib import Path
import sqlite3

import pytest

from npusim.prof_demo.database import database_handler
from npusim.prof_demo.reports.summary import SummaryReporter

SCHEMA_SQL = Path(__file__).resolve().parents[2] / "npusim" / "prof_demo" / "schema.sql"


@pytest.fixture
def empty_prof_demo_db(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        ATTACH DATABASE ':memory:' AS sim;
        CREATE TABLE sim.KernelInfo (KernelInfoAttr TEXT, KernelInfoVal ANY);
        CREATE TABLE sim.ExecutedInstructions (
            ExecInstrId INTEGER PRIMARY KEY, SourceInstrAddr INTEGER,
            ExecInstrTickStart INTEGER, ExecInstrTickEnd INTEGER,
            ExecInstrName TEXT, ExecInstrParams TEXT, InstrTypeId INTEGER,
            ExecInstrCoreId INTEGER, CoreTypeId INTEGER, ExtendParams TEXT
        );
        CREATE TABLE ExecutedInstructionsAdjusted (
            ExecInstrId INTEGER PRIMARY KEY, SourceInstrAddr INTEGER,
            ExecInstrTickStart INTEGER, ExecInstrTickEnd INTEGER,
            ExecInstrName TEXT, ExecInstrParams TEXT, InstrTypeId INTEGER,
            ExecInstrCoreId INTEGER, CoreTypeId INTEGER, ExtendParams TEXT
        );
        CREATE VIEW ExecutedInstructions AS SELECT * FROM ExecutedInstructionsAdjusted;
        CREATE TABLE ExtendParamsProjection (
            ExecInstrId INTEGER, is_sync_instr INTEGER, src_mem TEXT, dst_mem TEXT,
            data_type TEXT, m_step INTEGER, k_step INTEGER, src_stride INTEGER, dst_stride INTEGER,
            repeat_times INTEGER, burst_len INTEGER, n_burst INTEGER, block_len INTEGER,
            block_num INTEGER, instr_type TEXT, processed_bytes INTEGER, dst_ub_mask INTEGER
        );
    """)
    conn.executescript(SCHEMA_SQL.read_text(encoding="utf-8"))
    monkeypatch.setattr(database_handler, "connection", conn)
    try:
        yield conn
    finally:
        conn.close()


def test_get_imbalance_ratio_returns_none_on_empty_executed_instructions(empty_prof_demo_db):
    assert empty_prof_demo_db.execute("SELECT COUNT(*) FROM ExecutedInstructions").fetchone()[0] == 0
    assert SummaryReporter.get_imbalance_ratio() is None


def test_get_top_level_diagnosis_handles_empty_executed_instructions(empty_prof_demo_db):
    diag = SummaryReporter.get_top_level_diagnosis({})
    assert diag == {
        "dominant_pipeline": None,
        "dominant_pipeline_util": None,
        "imbalance_ratio": None,
    }


def test_get_summary_handles_missing_ai_core_active(empty_prof_demo_db):
    empty_prof_demo_db.executemany(
        "INSERT INTO sim.KernelInfo (KernelInfoAttr, KernelInfoVal) VALUES (?, ?)",
        [("frequency_ghz", 1.8), ("exec_time_ticks", 1000)],
    )
    empty_prof_demo_db.execute(
        """
        INSERT INTO sim.ExecutedInstructions (
            ExecInstrId, SourceInstrAddr, ExecInstrTickStart, ExecInstrTickEnd,
            ExecInstrName, ExecInstrParams, InstrTypeId, ExecInstrCoreId, CoreTypeId, ExtendParams
        ) VALUES (1, 0, 0, 100, 'ADD', '', 1, 0, 1, '')
        """
    )
    summary = SummaryReporter().get_summary()
    assert summary["kernel_info"] == {"frequency_ghz": 1.8, "kernel_total_clocks": 1000}
    assert summary["pipe_utilization"] == {"pipeline_util_summary": {}}
    assert summary["top_level_diagnosis"]["imbalance_ratio"] is None


def test_get_imbalance_ratio_computes_ratio_for_multiple_cores(empty_prof_demo_db):
    empty_prof_demo_db.executemany(
        """
        INSERT INTO ExecutedInstructionsAdjusted (
            ExecInstrId, SourceInstrAddr, ExecInstrTickStart, ExecInstrTickEnd,
            ExecInstrName, ExecInstrParams, InstrTypeId, ExecInstrCoreId, CoreTypeId, ExtendParams
        ) VALUES (?, 0, ?, ?, 'ADD', '', 1, ?, 1, '')
        """,
        [
            (1, 0, 100, 0),
            (2, 0, 250, 1),
        ],
    )
    assert SummaryReporter.get_imbalance_ratio() == 2.5
