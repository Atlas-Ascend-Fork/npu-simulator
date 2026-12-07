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

"""Unit tests for Ascend950ScalarInstructionPerCycleAnalyzer."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from npusim.prof.src.backend.analyzers.david.scalar_ipc_analyzer import (
    Ascend950ScalarInstructionPerCycleAnalyzer,
)
from npusim.prof.src.backend.database import database_handler
from npusim.prof.src.common.biprof_context import biprof_ctx
from npusim.prof.src.common.biprof_enum import InstrType


class ScalarIpcAnalyzerTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self._old_ctx = dict(biprof_ctx.__dict__)
        self.addCleanup(self._restore_biprof_ctx)
        biprof_ctx.init(SimpleNamespace(core_id="all", memory_utilization=False))
        database_handler.disconnect()
        database_handler.connect(str(Path(self._temp.name) / "scalar_ipc.db"))
        self.addCleanup(database_handler.disconnect)
        database_handler.execute_script("""
            CREATE TABLE ExecutedInstructions(
                ExecInstrId INTEGER PRIMARY KEY, SourceInstrAddr INTEGER,
                ExecInstrTickStart INTEGER, ExecInstrTickEnd INTEGER,
                ExecInstrName TEXT, ExecInstrParams TEXT, InstrTypeId INTEGER,
                ExecInstrCoreId INTEGER, CoreTypeId INTEGER, ExtendParams TEXT
            );
            CREATE TABLE DispatchTime(ExecInstrId INTEGER, DispatchTimeTick INTEGER);
            CREATE TABLE KernelInfo(KernelInfoAttr TEXT, KernelInfoVal TEXT);
        """)
        self.analyzer = Ascend950ScalarInstructionPerCycleAnalyzer()

    def test_process_computes_average_ipc_and_drops_temp_indices(self):
        # core 0 subcore 0 忽略 RVECEX 后保留 3 条 SCALAR 指令
        self._insert_instr(1, InstrType.SCALAR.value, core_id=0, core_type_id=0, tick_start=10)
        self._insert_instr(2, InstrType.SCALAR.value, core_id=0, core_type_id=0, tick_start=15)
        self._insert_instr(3, InstrType.SCALAR.value, core_id=0, core_type_id=0, tick_start=20)
        self._insert_instr(4, InstrType.RVECEX.value, core_id=0, core_type_id=0, tick_start=100)
        # core 0 subcore 1 优先采用 DispatchTime 作为起始时间
        self._insert_instr(5, InstrType.SCALAR.value, core_id=0, core_type_id=1, tick_start=50, dispatch_tick=0)
        self._insert_instr(6, InstrType.SCALAR.value, core_id=0, core_type_id=1, tick_start=60, dispatch_tick=5)
        # core 1 subcore 0 贡献两组 SCALAR 指令样本
        self._insert_instr(7, InstrType.SCALAR.value, core_id=1, core_type_id=0, tick_start=0)
        self._insert_instr(8, InstrType.SCALAR.value, core_id=1, core_type_id=0, tick_start=10)
        database_handler.commit()

        self.analyzer.process()

        self.assertEqual(self._get_saved_scalar_ipc(), "0.28")
        self.assertEqual(self._list_scalar_ipc_indices(), [])

    def test_process_skips_zero_cycle_subcore_and_zero_ipc_core(self):
        # core 0: subcore 0 valid (2/4=0.5), subcore 1 zero cycles -> core0=0.5
        self._insert_instr(1, InstrType.SCALAR.value, core_id=0, core_type_id=0, tick_start=10)
        self._insert_instr(2, InstrType.SCALAR.value, core_id=0, core_type_id=0, tick_start=14)
        self._insert_instr(3, InstrType.SCALAR.value, core_id=0, core_type_id=1, tick_start=20)
        # core 1: only zero-cycle subcore -> skipped without ZeroDivisionError
        self._insert_instr(4, InstrType.SCALAR.value, core_id=1, core_type_id=0, tick_start=30)
        database_handler.commit()

        self.analyzer.process()

        self.assertEqual(self._get_saved_scalar_ipc(), "0.5")
        self.assertEqual(self._list_scalar_ipc_indices(), [])

    def test_process_falls_back_to_zero_when_no_valid_cycles_or_rows(self):
        self.analyzer.process()
        self.assertEqual(self._get_saved_scalar_ipc(), "0.0")
        self.assertEqual(self._list_scalar_ipc_indices(), [])

        database_handler.execute("DELETE FROM KernelInfo")
        self._insert_instr(1, InstrType.SCALAR.value, core_id=0, core_type_id=0, tick_start=10)
        self._insert_instr(2, InstrType.RVECEX.value, core_id=0, core_type_id=1, tick_start=20)
        database_handler.commit()

        self.analyzer.process()
        self.assertEqual(self._get_saved_scalar_ipc(), "0.0")
        self.assertEqual(self._list_scalar_ipc_indices(), [])

    def test_process_drops_indices_when_processing_raises(self):
        self._insert_instr(1, InstrType.SCALAR.value, core_id=0, core_type_id=0, tick_start=10)
        self._insert_instr(2, InstrType.SCALAR.value, core_id=0, core_type_id=0, tick_start=20)
        database_handler.commit()

        with patch.object(self.analyzer, "get_stats", side_effect=RuntimeError("boom")), self.assertRaises(
            RuntimeError
        ):
            self.analyzer.process()

        self.assertEqual(self._list_scalar_ipc_indices(), [])

    def _restore_biprof_ctx(self):
        biprof_ctx.__dict__.clear()
        biprof_ctx.__dict__.update(self._old_ctx)

    def _insert_instr(self, instr_id, instr_type_id, core_id, core_type_id, tick_start, dispatch_tick=None):
        database_handler.execute(
            "INSERT INTO ExecutedInstructions VALUES (?, 0, ?, ?, 'NOP', '', ?, ?, ?, '')",
            (instr_id, tick_start, tick_start + 1, instr_type_id, core_id, core_type_id),
        )
        if dispatch_tick is not None:
            database_handler.execute("INSERT INTO DispatchTime VALUES (?, ?)", (instr_id, dispatch_tick))

    def _get_saved_scalar_ipc(self):
        row = database_handler.execute(
            "SELECT KernelInfoVal FROM KernelInfo WHERE KernelInfoAttr = 'scalar_ipc'"
        ).fetchone()
        return row["KernelInfoVal"] if row is not None else None

    def _list_scalar_ipc_indices(self):
        rows = database_handler.execute(
            "SELECT name FROM sqlite_master WHERE type='index' "
            "AND name IN ('idx_ei_scalar_ipc_covering', 'idx_dt_exec_instr_tick')"
        ).fetchall()
        return [row["name"] for row in rows]


if __name__ == "__main__":
    unittest.main()
