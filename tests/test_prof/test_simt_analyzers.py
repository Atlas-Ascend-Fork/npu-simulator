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

"""Tests for SIMT warp occupancy and utilization."""

import unittest
from unittest.mock import patch

from npusim.prof.src.backend.analyzers.david.warp_occupancy_analyzer import Ascend950WarpOccupancyAnalyzer
from npusim.prof.src.backend.database import database_handler
from npusim.prof.src.common.biprof_constants import MAX_SIMT_WARPS


class SimtAnalyzerTests(unittest.TestCase):
    def setUp(self):
        database_handler.disconnect()
        with patch.object(database_handler, "DB_LOCK_TIMEOUT", 30):
            database_handler.connect(":memory:")
        self.addCleanup(database_handler.disconnect)
        database_handler.execute_script("""
            CREATE TABLE ExecutedInstructions(
                ExecInstrId INTEGER PRIMARY KEY, SourceInstrAddr INTEGER, ExecInstrName TEXT,
                ExecInstrTickStart INTEGER, ExecInstrTickEnd INTEGER, ExecInstrCoreId INTEGER,
                CoreTypeId INTEGER, ExtendParams TEXT
            );
            CREATE TABLE SIMTWarpOccupancy(ExecInstrId INTEGER, WarpOccupancy REAL);
            CREATE TABLE SIMTWarpUtilization(
                SIMTBlockId INTEGER, WarpId INTEGER, TickStart INTEGER, Duration INTEGER,
                WarpUtilization REAL, CoreId INTEGER
            );
        """)

    def test_occupancy_isolates_launches_and_subcores(self):
        database_handler.execute_script("""
            INSERT INTO ExecutedInstructions VALUES
                (1, 0, 'SIMT_END', 0, 2, 0, 2, '{"warp_id":9,"exec_mask":1}'),
                (2, 0, 'VF_SIMT', 4, 20, 0, 2, '{}'),
                (3, 0, 'VF_SIMT', 5, 20, 0, 3, '{}'),
                (4, 0, 'SIMT_S2R', 5, 10, 0, 2, '{"warp_id":0}'),
                (5, 0, 'SIMT_END', 9, 15, 0, 2, '{"warp_id":0,"exec_mask":15}'),
                (6, 0, 'SIMT_END', 8, 13, 0, 2, '{"warp_id":1}'),
                (7, 0, 'SIMT_END', 7, 12, 0, 3, '{"warp_id":0,"exec_mask":0}'),
                (8, 0, 'SIMT_END', 19, 21, 0, 2, '{"warp_id":2,"exec_mask":1}'),
                (9, 0, 'VF_SIMT', 25, 30, 0, 2, '{}'),
                (10, 0, 'VF_SIMT', 31, 35, 0, 2, '{}'),
                (11, 0, 'SIMT_END', 32, 32, 0, 2, '{"warp_id":0,"exec_mask":1}');
        """)
        with patch.object(Ascend950WarpOccupancyAnalyzer, "get_active_cores", return_value=[0]):
            analyzer = Ascend950WarpOccupancyAnalyzer()
            analyzer.process()
            analyzer.process()
        occupancies = database_handler.execute("SELECT * FROM SIMTWarpOccupancy ORDER BY ExecInstrId").fetchall()
        self.assertEqual([tuple(row) for row in occupancies], [(2, 1.5 / MAX_SIMT_WARPS), (3, 1 / MAX_SIMT_WARPS)])
        utilization = database_handler.execute("SELECT * FROM SIMTWarpUtilization ORDER BY TickStart").fetchall()
        self.assertEqual([tuple(row) for row in utilization], [(0, 0, 5, 10, 0.125, 0), (3, 0, 7, 5, 0.0, 0)])
