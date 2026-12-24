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

"""Edge-case regression tests for prof_demo vf_report."""

import sqlite3

import pytest

from npusim.prof_demo.database import database_handler
from npusim.prof_demo.reports.vf_report import scalar_ipc_overall


@pytest.fixture
def vf_report_db(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE ExecutedInstructions (
            ExecInstrId INTEGER PRIMARY KEY, SourceInstrAddr INTEGER,
            ExecInstrTickStart INTEGER, ExecInstrTickEnd INTEGER,
            ExecInstrName TEXT, ExecInstrParams TEXT, InstrTypeId INTEGER,
            ExecInstrCoreId INTEGER, CoreTypeId INTEGER, ExtendParams TEXT
        );
    """)
    monkeypatch.setattr(database_handler, "connection", conn)
    try:
        yield conn
    finally:
        conn.close()


def test_scalar_ipc_overall_returns_none_when_no_active_cores(vf_report_db):
    assert scalar_ipc_overall() is None


def test_scalar_ipc_overall_returns_none_when_subcore_span_is_zero(vf_report_db):
    vf_report_db.execute(
        """
        INSERT INTO ExecutedInstructions (
            ExecInstrId, SourceInstrAddr, ExecInstrTickStart, ExecInstrTickEnd,
            ExecInstrName, ExecInstrParams, InstrTypeId, ExecInstrCoreId, CoreTypeId, ExtendParams
        ) VALUES (1, 0, 10, 10, 'ADD', '', 1, 0, 1, '')
        """
    )
    assert scalar_ipc_overall() is None


def test_scalar_ipc_overall_computes_text_ipc_for_valid_core(vf_report_db):
    vf_report_db.executemany(
        """
        INSERT INTO ExecutedInstructions (
            ExecInstrId, SourceInstrAddr, ExecInstrTickStart, ExecInstrTickEnd,
            ExecInstrName, ExecInstrParams, InstrTypeId, ExecInstrCoreId, CoreTypeId, ExtendParams
        ) VALUES (?, 0, ?, ?, 'ADD', '', 1, 0, 1, '')
        """,
        [
            (1, 10, 15),
            (2, 20, 25),
            (3, 30, 35),
        ],
    )
    # 3 instructions over span (30 - 10) = 20 -> 0.15
    assert scalar_ipc_overall() == "0.15"
