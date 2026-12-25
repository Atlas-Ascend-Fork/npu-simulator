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

from unittest.mock import patch

from npusim.prof.src.backend.elf_object_reader import (
    DebugInfo,
    ElfObjectReader,
    Instruction,
    ProcessedObjData,
    Section,
    SourceFile,
    SourceLine,
)
from npusim.prof.src.common.biprof_constants import NOT_AVAILABLE, UNKNOWN
from npusim.prof.src.common.biprof_enum import ArchName, InstrQueueType


def test_read_maps_disassembly_to_source_lines(tmp_path):
    source = tmp_path / "kernel.asc"
    source.write_text("// kernel\nadd();\n", encoding="utf-8")
    lines = [
        "Disassembly of section .text:",
        "0000000000000000 <kernel>:",
        "   0:\t02004880\tMOV\t\tX0, PARA_BASE",
        f"; {source}:2",
        "   4:\t07c10000\tMOVK\t\tX0, #0, #3",
    ]
    reader = ElfObjectReader(ArchName.V100, str(tmp_path))
    with patch.object(reader, "read_as_text", return_value=lines):
        data = reader.read("device.o", "kernel")

    assert data == ProcessedObjData(
        sections=[Section(".text")],
        source_files=[SourceFile(str(source.resolve()))],
        source_lines=[SourceLine(0, 2, "add();")],
        instructions=[
            Instruction(0, 0, "02004880", "MOV X0, PARA_BASE", None, None),
            Instruction(0, 4, "07c10000", "MOVK X0, #0, #3", 0, None),
        ],
        debug_info=[DebugInfo(0, 0, 2)],
    )


def test_read_reuses_source_lines_and_preserves_missing_locations(tmp_path):
    source = tmp_path / "kernel.asc"
    source.write_text("add();\n", encoding="utf-8")
    missing = tmp_path / "missing.asc"
    lines = [
        "Disassembly of section .text:",
        "0000000000000000 <kernel_mix_aiv>:",
        f"; {source}:1",
        "   0: ffffffff <unknown>",
        f"; {source}:1",
        "   4: <not available>",
        f"; {missing}:8",
        "   8:\t02004880\tMOV\tX0, PARA_BASE",
    ]
    reader = ElfObjectReader(ArchName.V100, str(tmp_path))
    with patch.object(reader, "read_as_text", return_value=lines):
        data = reader.read("device.o", "kernel")

    assert data.source_files == [SourceFile(str(source.resolve())), SourceFile(str(missing.resolve()))]
    assert data.source_lines == [SourceLine(0, 1, "add();")]
    assert data.debug_info == [DebugInfo(0, 0, 1), DebugInfo(0, 0, 1), DebugInfo(1, None, 8)]
    simd = InstrQueueType.SIMD.value
    assert data.instructions == [
        Instruction(0, 0, "ffffffff", UNKNOWN, 0, simd),
        Instruction(0, 4, NOT_AVAILABLE, NOT_AVAILABLE, 1, simd),
        Instruction(0, 8, "02004880", "MOV X0, PARA_BASE", 2, simd),
    ]
