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

from dataclasses import astuple, dataclass
import logging as log
import functools
import re
from typing import Callable, Dict, List, Optional, Tuple
import bisect
import sqlite3

from npusim.prof.src.backend.database import database_handler
from npusim.prof.src.backend.analyzers.base.analyzer_base import IAnalyzer
import npusim.prof.src.common.utils as utils


@dataclass
class BasicBlockInfo:
    addr: int
    length: int
    name: str

    def __str__(self) -> str:
        return f"{self.name}"


class BasicBlockAnalyzer(IAnalyzer):
    def __init__(self) -> None:
        super().__init__()
        self._basic_blocks: Dict[int, BasicBlockInfo] = {}
        self._jumps: List[Tuple[Optional[int], int]] = []
        self._basic_block_relations: List[Tuple[int, int]] = []
        self._branch_instr_processors: Dict[str, Callable] = {
            "JUMP": self._process_jump,
            "JUMPC": self._process_jump,
            "JUMPCMP": self._process_jump,
        }

    @staticmethod
    def get_name() -> str:
        return "basic_block"

    @staticmethod
    def _fetch_source_rows() -> List[sqlite3.Row]:
        cur = database_handler.execute("""
        SELECT SourceInstrAddr, SourceInstrText,
            SourceInstrEncoding
        FROM SourceInstructions
        ORDER BY SourceInstrAddr
        """)
        return cur.fetchall()

    @classmethod
    @functools.lru_cache(maxsize=1)
    def get_scalar_terminator_instrs(cls) -> List[str]:
        return [
            # v220
            "END",
            "JUMP",
            "JUMPC",
            "JUMPR",
            "CALL",
            "CALLR",
            "RET",
            "LOOP",
            "ENDLOOP",
            "JUMPCMP",
        ]

    @classmethod
    @functools.lru_cache(maxsize=1)
    def get_terminator_instrs(cls) -> List[str]:
        return cls.get_scalar_terminator_instrs()

    def insert_bb(self, start_address: int) -> None:
        # Basic blocks are keyed by start address (first instruction's PC).
        # Each block spans from its start to the next block's start address.
        if start_address not in self._basic_blocks:
            self._basic_blocks[start_address] = BasicBlockInfo(
                start_address,
                0,
                "",
            )

    @functools.lru_cache()
    def get_bb_start_pos(self, terminator_addr: int) -> Optional[int]:
        # Given an instruction address, find which basic block it belongs to.
        # Returns the start address of the containing basic block.
        # (e.g. addr 0x105 with blocks [0x100, 0x108] -> returns 0x100)
        sorted_keys = sorted(self._basic_blocks)
        idx = bisect.bisect_right(sorted_keys, terminator_addr)
        if idx == 0:
            return None
        return sorted_keys[idx - 1]

    def process(self) -> None:
        # CFG construction from static disassembly: identify basic block
        # starts from terminators and branch targets, compute block names and
        # lengths, then build jump and fall-through relations.
        rows = self._fetch_source_rows()
        source_length = self._scan_source_rows(rows)
        self._finalize_basic_blocks(source_length)
        self._insert_basic_blocks()
        self._insert_jumps()
        self._append_fallthrough_jumps(rows)
        self._build_basic_block_relations()
        self._insert_basic_block_relations()

    def cleanup(self) -> None:
        self._basic_blocks.clear()
        self._jumps.clear()
        self._basic_block_relations.clear()

    def _scan_source_rows(self, rows: List[sqlite3.Row]) -> int:
        # Assume that the first analyzed instruction has default length.
        prev_instr_length = 4
        prev_instr_addr = None
        source_length = 0
        for row in rows:
            addr = int(row["SourceInstrAddr"])
            text = str(row["SourceInstrText"])
            instr_name = text.split(" ")[0].split(".", 1)[0]
            instr_length = utils.get_instr_length(text)
            bb_start_address = addr + instr_length
            source_length = max(source_length, bb_start_address)

            # Start a new basic block after every branch/jump terminator.
            if prev_instr_addr is None:
                self.insert_bb(addr)
                prev_instr_addr = -prev_instr_length
            if addr < prev_instr_addr + prev_instr_length:
                # Skip continuation words of multi-word instructions.
                continue
            if instr_name in self.get_terminator_instrs():
                self.insert_bb(bb_start_address)
            prev_instr_length = instr_length
            prev_instr_addr = addr

            # Branch targets discovered from instruction operands also start BBs.
            if instr_name in self._branch_instr_processors:
                self._branch_instr_processors[instr_name](row)
        return source_length

    def _finalize_basic_blocks(self, source_length: int) -> None:
        sorted_bb_start = sorted(self._basic_blocks)
        # Assign sequential names: "Basic Block 0", "Basic Block 1", ...
        for idx, key in enumerate(sorted_bb_start):
            self._basic_blocks[key].name = f"Basic Block {idx}"

        # Compute block lengths: each block ends where the next one begins.
        # Last block ends at the highest instruction address + its length.
        for idx, key in enumerate(sorted_bb_start[:-1]):
            bb_start = sorted_bb_start[idx]
            bb_end = sorted_bb_start[idx + 1]
            self._basic_blocks[key].length = bb_end - bb_start
        self._basic_blocks[sorted_bb_start[-1]].length = source_length - sorted_bb_start[-1]

    def _append_fallthrough_jumps(self, rows: List[sqlite3.Row]) -> None:
        # Add fall-through edges for basic blocks without an explicit terminator.
        last_instr = None
        for row in rows:
            addr = int(row["SourceInstrAddr"])
            if last_instr:
                text = last_instr["SourceInstrText"]
                instr_name = text.split(" ")[0]
            if addr in self._basic_blocks and last_instr and instr_name not in self.get_terminator_instrs():
                prev_bb = self.get_bb_start_pos(last_instr["SourceInstrAddr"])
                self._jumps.append((prev_bb, addr))
            last_instr = row

    def _build_basic_block_relations(self) -> None:
        errors_detected = False
        for jump_start, jump_end in list(set(self._jumps)):
            start_bb = self.get_bb_start_pos(jump_start)
            if start_bb is None:
                errors_detected = True
                continue
            self._basic_block_relations.append((start_bb, jump_end))
        if errors_detected:
            log.warning("Broken basic block mapping is detected, CFG may be not accurate")

    def _process_jump(self, row: sqlite3.Row) -> None:
        addr = int(row["SourceInstrAddr"])
        text = str(row["SourceInstrText"])
        start_pc = database_handler.get_start_pc()
        # Instruction was not executed by simulator
        if "PC:" not in text:
            return
        jump_value = self.extract_int_value(r"PC:(?:0x)?([0-9a-f]+)", text, 16)
        bb_start_address = jump_value - start_pc
        self.insert_bb(bb_start_address)
        self._jumps.append((addr, bb_start_address))
        # if jump is conditional there is an additional jump
        # to the next instruction (PC + instr_length)
        if re.search(r"JUMP(C|CMP)\s", text) or re.search(r"jumpci\s", text):
            instr_length = utils.get_instr_length(text)
            self._jumps.append((addr, addr + instr_length))

    def _insert_basic_blocks(self) -> None:
        database_handler.executemany(
            """
        INSERT INTO BasicBlocks (
            SourceInstrAddr,
            BBLength,
            BBName)
        VALUES (?, ?, ?)
        """,
            [astuple(bb_info) for bb_info in self._basic_blocks.values()],
        )

    def _insert_basic_block_relations(self) -> None:
        database_handler.executemany(
            """
        INSERT INTO BasicBlocksRelations (
            StartBlockId,
            EndBlockId)
        VALUES (?, ?)
        """,
            list(set(self._basic_block_relations)),
        )

    def _insert_jumps(self) -> None:
        database_handler.executemany(
            """
        INSERT INTO JumpsDescription (Src, Dst) VALUES (?, ?)
        """,
            list(set(self._jumps)),
        )
