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

from collections import defaultdict
import os
import io
import re
import logging as log
from typing import Dict, OrderedDict, Set, Tuple, Optional, List
from dataclasses import dataclass, field

from npusim.prof.src.common.biprof_constants import NOT_AVAILABLE, UNKNOWN
from npusim.prof.src.common.biprof_enum import ArchName, InstrQueueType
from npusim.prof.src.common.utils import Tool
from npusim.prof.src.common.stage_reporter import StageReporter
from npusim.prof.src.common.biprof_context import biprof_ctx


@dataclass(frozen=True)
class Section:
    name: str


@dataclass(frozen=True)
class SourceFile:
    full_path: str


@dataclass(frozen=True)
class SourceLine:
    file_id: int
    line_num: int
    text: str


@dataclass(frozen=True)
class Instruction:
    section_id: int
    addr: int
    encoding: str
    text: str
    debug_info_id: Optional[int]
    qtype_value: Optional[int]


@dataclass(frozen=True)
class DebugInfo:
    file_id: Optional[int]
    line_id: Optional[int]
    line_num: int


@dataclass(frozen=True)
class BasicBlock:
    addr: int
    length: int
    name: str


@dataclass(frozen=True)
class FunctionInfo:
    addr: int
    size: int
    name: str
    is_kernel: bool


# Note that indices in that data start from 0, and
# it's required to increase them (+1)
# before inserting into the database
@dataclass(frozen=True)
class ProcessedObjData:
    sections: List[Section] = field(default_factory=list)
    source_files: List[SourceFile] = field(default_factory=list)
    source_lines: List[SourceLine] = field(default_factory=list)
    instructions: List[Instruction] = field(default_factory=list)
    debug_info: List[DebugInfo] = field(default_factory=list)
    basic_blocks: List[BasicBlock] = field(default_factory=list)


# A simple dict
# (section_id, instr_addr) -> debug_info_id (or None)
InstructionsToDebugMapping = Dict[Tuple[int, int], Optional[int]]

cube_function_endings = [
    "_mix_aic",
]
vec_function_endings = [
    "_mix_aiv",
    "_vector_thread",
    "_simt_entry",
]


class ObjdumpPatterns:
    section_pattern = re.compile(r"^\s*Disassembly of section (?P<section_name>[a-zA-Z0-9\._]+):$")
    function_pattern = re.compile(
        r"^\s*(?:[0-9a-fA-F]){16} "
        r"<(?P<function_name>[a-zA-Z0-9_$.]+\w*)(?:\$[a-zA-Z_]+)?>:$"
    )
    user_file_pattern = re.compile(
        r"^\s*;*\s*(?P<file_path>/(?:[a-zA-Z0-9\._\-@ ]*/)*"
        r"(?!__davinci|__clang)[a-zA-Z0-9\._\- ]*):(?P<line_num>[0-9]+)$"
    )
    unknown_pattern = re.compile(
        r"^\s*(?P<addr>[a-f0-9]+):\s*(?P<encoding>"
        r"[a-f0-9]+)\s*<unknown>$"
    )
    not_available_pattern = re.compile(r"^\s*(?P<addr>[a-f0-9]+): <not available>$")
    instruction_pattern = re.compile(
        r"^\s*(?P<addr>[a-f0-9]+):\s+(?P<encoding>"
        r"(?:[a-f0-9]{2}[ ]?){4,16})\s+(?P<text>.+)$"
    )

    sym_table_func_pattern = re.compile(
        r"(?P<addr>[0-9a-fA-F]+)\s+(?P<bind>[a-z])\s+"
        r"F\s+\.text\s+(?P<size>[0-9a-fA-F]+)\s+(?P<name>[0-9A-Za-z_.$]+)"
    )

    text_section_4bytes_pattern = re.compile(r" ([0-9a-fA-F]{8})")


class ElfObjectReader:
    TABS_PAT = re.compile(r"\t+")
    TAGS_PAT = re.compile(r"<[^>]*>")

    def __init__(self, arch: ArchName, workspace: str) -> None:
        self.arch = arch
        self.workspace = workspace
        self._local_aliases: Dict[str, Set[str]] = {}

    @classmethod
    def _clean_instruction_text(cls, text: str) -> str:
        text = cls.TABS_PAT.sub(" ", text)
        return cls.TAGS_PAT.sub("", text)

    @staticmethod
    def _clean_function_name(function_name: str) -> str:
        return re.sub(r"(\.\d+|\$local)*$", "", function_name)

    @classmethod
    def _read_objdump_lines(
        cls, objdump_lines: List[str]
    ) -> Tuple[
        List[Section],
        List[SourceFile],
        List[SourceLine],
        List[Instruction],
        List[DebugInfo],
        InstructionsToDebugMapping,
    ]:
        sections: List[Section] = []
        source_files_map: OrderedDict[SourceFile, int] = OrderedDict()
        source_lines_map: OrderedDict[SourceLine, int] = OrderedDict()
        source_file_lines: Dict[str, List[str]] = {}
        instructions: List[Instruction] = []
        debug_info: List[DebugInfo] = []
        instrs_to_debug_mapping: InstructionsToDebugMapping = {}

        cur_qtype_value: Optional[int] = None

        def add_instruction(instr_addr: int, instr_encoding: str, instr_text: str) -> None:
            section_id = len(sections) - 1
            debug_info_id = len(debug_info) - 1 if debug_info else None
            instructions.append(
                Instruction(
                    section_id,
                    instr_addr,
                    instr_encoding,
                    instr_text,
                    debug_info_id,
                    cur_qtype_value,
                )
            )
            instrs_to_debug_mapping[(section_id, instr_addr)] = debug_info_id

        for line in objdump_lines:
            # Section name
            match = ObjdumpPatterns.section_pattern.fullmatch(line)
            if match:
                sections.append(Section(match["section_name"]))
                continue
            # Function name (global (kernel) or some other function's name)
            match = ObjdumpPatterns.function_pattern.fullmatch(line)
            if match:
                function_name = match["function_name"]
                cur_qtype_value = cls.get_function_type_by_name(function_name)
            # Source file path & line number
            file_id, line_id = None, None
            match = ObjdumpPatterns.user_file_pattern.fullmatch(line)
            if match:
                file_path = os.path.realpath(match["file_path"])
                line_num = int(match["line_num"])
                file_id = source_files_map.get(SourceFile(file_path), None)
                if file_id is None:
                    file_id = len(source_files_map)
                    source_files_map[SourceFile(file_path)] = file_id
                # Repeated DWARF locations are often followed immediately by
                # assembly, not source text. Read the actual numbered line.
                if file_path not in source_file_lines:
                    source_file_lines[file_path] = []
                    if os.path.isfile(file_path):
                        try:
                            with open(file_path, encoding="utf-8", errors="replace") as source_file:
                                source_file_lines[file_path] = [line.rstrip("\n") for line in source_file]
                        except OSError as error:
                            log.warning("Cannot read source file %s: %s", file_path, error)
                file_lines = source_file_lines[file_path]
                if 0 < line_num <= len(file_lines):
                    source_line = SourceLine(file_id, line_num, file_lines[line_num - 1])
                    line_id = source_lines_map.get(source_line)
                    if line_id is None:
                        line_id = len(source_lines_map)
                        source_lines_map[source_line] = line_id
                debug_info.append(DebugInfo(file_id, line_id, line_num))
                continue
            # Unknown instruction pattern
            # (some strange instruction for objdump)
            match = ObjdumpPatterns.unknown_pattern.fullmatch(line)
            if match:
                assert sections, "Unknown assembly instruction belongs to unknown section!"
                add_instruction(int(match["addr"], base=16), match["encoding"], UNKNOWN)
                continue
            # Not available instruction pattern
            # (some known but hidden instruction)
            match = ObjdumpPatterns.not_available_pattern.fullmatch(line)
            if match:
                assert sections, "Not available assembly instruction belongs to unknown section!"
                add_instruction(int(match["addr"], base=16), NOT_AVAILABLE, NOT_AVAILABLE)
                continue
            # Source instruction
            match = ObjdumpPatterns.instruction_pattern.fullmatch(line)
            if match:
                assert sections, "Assembly instruction belongs to unknown section!"
                add_instruction(
                    int(match["addr"], base=16),
                    match["encoding"],
                    cls._clean_instruction_text(match["text"]),
                )
                continue
        _read_objdump_lines = (
            sections,
            list(source_files_map.keys()),
            list(source_lines_map.keys()),
            instructions,
            debug_info,
            instrs_to_debug_mapping,
        )
        return _read_objdump_lines

    @staticmethod
    def _should_read_function(is_global: bool, is_other: bool, read_kernels: bool, read_other: bool) -> bool:
        return (is_global and read_kernels) or (is_other and read_other)

    # Uses llvm-objdump
    def read_functions_info(
        self, obj_path: str, read_kernels: bool = True, read_other: bool = True
    ) -> List[FunctionInfo]:
        functions_info = []

        objdump = Tool("llvm-objdump")
        cmd = ["-t", obj_path]
        ret = objdump.run(cmd, self.workspace, capture_output=True)
        ret.check_returncode()

        aliases = set()
        for line in io.StringIO(ret.stdout):
            fields = line.split()
            if fields and ".text" in fields and fields[-1].endswith("$local"):
                aliases.add(fields[-1])
            match = ObjdumpPatterns.sym_table_func_pattern.match(line)
            if match is not None:
                addr = int(match["addr"], 16)
                bind = match["bind"]
                name = match["name"]
                size = int(match["size"], 16)
                is_global = bind == "g"  # kernels are "global"
                is_other = bind in ["l", "w"]  # other functions are not
                if self._should_read_function(is_global, is_other, read_kernels, read_other):
                    function_info = FunctionInfo(
                        addr=addr,
                        size=size,
                        name=name,
                        is_kernel=is_global,
                    )
                    functions_info.append(function_info)
        self._local_aliases[obj_path] = aliases
        return functions_info

    # Recognizes function type by its name.
    # Returns:
    # InstrQueueType.CUBE: if this function contains CUBE instructions;
    # InstrQueueType.SIMD: if this function contains VEC instructions;
    # None: if it's not easy to recognize the type of the function by its name.
    @classmethod
    def get_function_type_by_name(cls, function_name: str) -> Optional[int]:
        clean_function_name = cls._clean_function_name(function_name)

        if cls._ends_with_any(clean_function_name, cube_function_endings):
            return InstrQueueType.CUBE.value
        elif cls._ends_with_any(clean_function_name, vec_function_endings):
            return InstrQueueType.SIMD.value
        else:
            return None

    @staticmethod
    def _ends_with_any(name: str, endings: List[str]) -> bool:
        return any(name.endswith(ending) for ending in endings)

    # Returns groups of kernel function names
    # (see unit tests for example)
    @staticmethod
    def get_groups_from_function_names(function_names: Set[str]) -> Dict[str, Set[str]]:
        grouped_names: Dict[str, Set[str]] = defaultdict(set)
        for f_name in function_names:
            clean_name = f_name
            if f_name.endswith("_mix_aic") or f_name.endswith("_mix_aiv"):
                clean_name_tmp = f_name[: -len("_mix_ai*")]
                cond1 = f_name.endswith("_mix_aic") and f"{clean_name_tmp}_mix_aiv" in function_names
                cond2 = f_name.endswith("_mix_aiv") and f"{clean_name_tmp}_mix_aic" in function_names
                if cond1 or cond2:
                    clean_name = clean_name_tmp
                    grouped_names[clean_name].add(f_name)
                else:
                    grouped_names[clean_name].add(clean_name)
            else:
                grouped_names[clean_name].add(clean_name)
        return grouped_names

    # Uses llvm-objdump
    # (but bytes order differs from read_as_text results)
    def read_text_section_bytes(self, obj_path: str) -> bytearray:
        objdump = Tool("llvm-objdump")
        cmd = ["-s", "--section", ".text", obj_path]
        ret = objdump.run(cmd, self.workspace, capture_output=True)
        ret.check_returncode()

        bytes = bytearray()

        for line in io.StringIO(ret.stdout):
            bytes_4 = ObjdumpPatterns.text_section_4bytes_pattern.findall(line)
            for item in bytes_4:
                bytes += bytearray.fromhex(str(item))

        return bytes

    # Uses llvm-objdump
    def read_as_text(self, obj_path: str, additional_symbols: Optional[List[str]] = None) -> List[str]:
        objdump = Tool("llvm-objdump")
        cmd = ["-d", "--source", "--line-numbers"]
        if biprof_ctx.kernel_name:
            kernel_name = str(biprof_ctx.kernel_name)
            symbols = [kernel_name, kernel_name + "_mix_aic", kernel_name + "_mix_aiv"]
            # VF/SIMT bodies are separate symbols, not recursively emitted
            # by objdump when only the kernel entry is selected.
            symbols.extend(additional_symbols or [])
            if obj_path not in self._local_aliases:
                self.read_functions_info(obj_path)
            # Some compiler versions print only a non-function $local
            # alias at the kernel's address. Selecting the global name
            # alone then silently omits the scalar entry body.
            symbols.extend(
                name + "$local" for name in list(symbols) if name + "$local" in self._local_aliases[obj_path]
            )
            cmd.extend("--disassemble-symbols=" + name for name in dict.fromkeys(symbols))
        cmd.append(obj_path)
        res = objdump.run(cmd, self.workspace, capture_output=True)
        res.check_returncode()
        return res.stdout.splitlines()

    def read(self, obj_path: str, kernel_name: str, additional_symbols: Optional[List[str]] = None) -> ProcessedObjData:
        with StageReporter("Disassemble the kernel & retrieve source line mapping"):
            objdump_lines = self.read_as_text(obj_path, additional_symbols=additional_symbols)
            assert objdump_lines, "Disassembly info is not found"
        with StageReporter("Process assembly lines"):
            sections, source_files, source_lines, instructions, debug_info, _ = self._read_objdump_lines(objdump_lines)
        return ProcessedObjData(sections, source_files, source_lines, instructions, debug_info)
