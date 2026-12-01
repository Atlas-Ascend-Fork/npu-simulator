# -*- coding: utf-8 -*-
# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from pathlib import Path

import pytest

from npusim.prof.src.backend.analyzers.david import shared_bank_conflicts_analyzer
from npusim.prof.src.backend.database import DatabaseHandler


@pytest.fixture
def scatter_db(tmp_path, monkeypatch):
    database = DatabaseHandler()
    monkeypatch.setattr(shared_bank_conflicts_analyzer, "database_handler", database)
    database.connect(str(tmp_path / "scatter.db"))
    try:
        yield database
    finally:
        database.disconnect()


def test_simd_scatter_bank_conflicts_use_recorded_addresses(scatter_db):
    scatter_db.execute_script("""
        CREATE TABLE ExecutedInstructions (ExecInstrId INTEGER PRIMARY KEY, ExecInstrName TEXT);
        CREATE TABLE SgUbRwAcesses (ExecInstrId INTEGER, AccessedAddress INTEGER);
    """)
    sql_dir = Path(__file__).resolve().parents[2] / "npusim" / "prof" / "src" / "sql"
    for filename in ("bridge.sql", "analysis.sql"):
        scatter_db.execute_script((sql_dir / filename).read_text(encoding="utf-8"))
    scatter_db.execute("INSERT INTO ExecutedInstructions VALUES (1, 'RV_VSCATTER')")
    scatter_db.executemany("INSERT INTO SgUbRwAcesses VALUES (1, ?)", [(i * 256,) for i in range(8)])

    shared_bank_conflicts_analyzer.Ascend950SharedBankConflictsAnalyzer().process()

    rows = scatter_db.execute("SELECT ExecInstrId, ReadConflicts, WriteConflicts FROM UBBankConflicts")
    assert [tuple(row) for row in rows] == [(1, 0, 7)]
