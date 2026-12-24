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
"""Unit tests for VF instruction function-name extraction in CallStackAnalyzer."""

from contextlib import ExitStack
import unittest
from unittest import mock

from npusim.prof.src.backend.analyzers import call_stack_analyzer as csa


def _collect_vf_names(assembly_lines):
    captured = []
    fake_cursor = mock.MagicMock()
    fake_cursor.fetchone.return_value = (0,)
    with ExitStack() as stack:
        stack.enter_context(
            mock.patch.object(
                csa.database_handler, "get_kernel_name", return_value="kernel"
            )
        )
        stack.enter_context(
            mock.patch.object(
                csa.database_handler, "get_object_path", return_value="obj"
            )
        )
        stack.enter_context(
            mock.patch.object(csa.database_handler, "execute", return_value=fake_cursor)
        )
        stack.enter_context(
            mock.patch.object(csa, "DeviceObject", return_value=mock.MagicMock())
        )
        stack.enter_context(
            mock.patch.object(csa.DatabaseManager, "get_source_files", return_value={})
        )
        stack.enter_context(
            mock.patch.object(csa.biprof_ctx, "object_file", "obj", create=True)
        )
        analyzer = csa.CallStackAnalyzer()

    analyzer.assembly_lines = assembly_lines
    with mock.patch.object(
        analyzer,
        "run_symbolizer",
        side_effect=lambda _root, cf_name, _instrs: captured.append(cf_name) or True,
    ):
        analyzer.add_vf_funcs(0)
    return captured


class TestCallStackAnalyzerVfRegex(unittest.TestCase):
    def test_single_angle_bracket_extracts_function_name(self):
        lines = {"scalar_entry": [csa.AssemblyLine(1, "VF <vector_add_kernel>", 1, 1)]}
        self.assertEqual(_collect_vf_names(lines), ["vector_add_kernel"])

    def test_multiple_angle_brackets_extracts_first_segment(self):
        lines = {"scalar_entry": [csa.AssemblyLine(1, "VF <a> ... <b>", 1, 1)]}
        self.assertEqual(_collect_vf_names(lines), ["a"])

    def test_empty_and_non_vf_instructions_are_skipped(self):
        lines = {
            "scalar_entry": [
                csa.AssemblyLine(1, "VF <>", 1, 1),
                csa.AssemblyLine(2, "VEC <ignored_fn>", 1, 1),
                csa.AssemblyLine(3, "VF <valid_fn>", 1, 1),
            ]
        }
        self.assertEqual(_collect_vf_names(lines), ["valid_fn"])


if __name__ == "__main__":
    unittest.main()
