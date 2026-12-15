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

"""Unit tests for ArchDiagramAnalyzer throughput statistics."""

import unittest
from unittest.mock import MagicMock, patch

from npusim.prof.src.backend.analyzers.arch_diagram_analyzer import (
    AIV0_UB_MASK,
    AIV1_UB_MASK,
    ArchDiagramAnalyzer,
)


def _make_analyzer() -> ArchDiagramAnalyzer:
    with patch.object(ArchDiagramAnalyzer, "get_num_active_cores", return_value=1), patch.object(
        ArchDiagramAnalyzer, "get_kernel_exec_time_seconds", return_value=1.0
    ):
        return ArchDiagramAnalyzer()


class ArchDiagramThroughputTests(unittest.TestCase):
    def test_calc_throughput_stats_zero_duration_returns_zero_rate(self):
        instrs = [
            {"ProcessedBytes": 512, "TickStart": 10, "TickEnd": 10},
            {"ProcessedBytes": 256, "TickStart": 20, "TickEnd": 20},
        ]
        total_bytes, cnt, per_instr_tput = ArchDiagramAnalyzer.calc_throughput_stats(instrs)
        self.assertEqual(total_bytes, 768)
        self.assertEqual(cnt, 2)
        self.assertEqual(per_instr_tput, 0)

    def test_calc_throughput_stats_overlapping_intervals(self):
        instrs = [
            {"ProcessedBytes": 100, "TickStart": 10, "TickEnd": 30},
            {"ProcessedBytes": 200, "TickStart": 20, "TickEnd": 40},
        ]
        total_bytes, cnt, per_instr_tput = ArchDiagramAnalyzer.calc_throughput_stats(instrs)
        self.assertEqual(total_bytes, 300)
        self.assertEqual(cnt, 2)
        self.assertAlmostEqual(per_instr_tput, 5.0)

    def test_get_fixp_throughput_ub_zero_duration_returns_zero_rate(self):
        analyzer = _make_analyzer()
        cursor = MagicMock()
        cursor.fetchall.return_value = [
            (512, AIV0_UB_MASK | AIV1_UB_MASK, 15, 15),
        ]
        with patch(
            "npusim.prof.src.backend.analyzers.arch_diagram_analyzer.database_handler.execute",
            return_value=cursor,
        ):
            total_bytes, cnt, avg_bytes = analyzer.get_fixp_throughput_ub("L0C", "UB%", AIV0_UB_MASK)
        # get_fixp_throughput_ub halves ProcessedBytes when both AIV0_UB_MASK and
        # AIV1_UB_MASK are set (split across both AIV UBs): 512 / 2 == 256.0.
        self.assertEqual(total_bytes, 256.0)
        self.assertEqual(cnt, 1)
        self.assertEqual(avg_bytes, 0)

    def test_get_fixp_throughput_ub_positive_duration(self):
        analyzer = _make_analyzer()
        cursor = MagicMock()
        cursor.fetchall.return_value = [
            (400, AIV0_UB_MASK, 20, 10),
            (200, AIV0_UB_MASK, 30, 15),
        ]
        with patch(
            "npusim.prof.src.backend.analyzers.arch_diagram_analyzer.database_handler.execute",
            return_value=cursor,
        ):
            total_bytes, cnt, avg_bytes = analyzer.get_fixp_throughput_ub("L0C", "UB%", AIV0_UB_MASK)
        self.assertEqual(total_bytes, 600)
        self.assertEqual(cnt, 2)
        self.assertAlmostEqual(avg_bytes, 15.0)


if __name__ == "__main__":
    unittest.main()
