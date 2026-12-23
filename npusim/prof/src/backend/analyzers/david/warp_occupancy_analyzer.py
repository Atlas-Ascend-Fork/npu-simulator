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

from dataclasses import dataclass, astuple
from typing import List, Dict, Iterator, Tuple
from collections import defaultdict
import sqlite3

from npusim.prof.src.backend.database import database_handler
from npusim.prof.src.backend.analyzers.base.analyzer_base import IAnalyzer
from npusim.prof.src.common.biprof_constants import MAX_SIMT_WARPS
from npusim.prof.src.common.extend_params import ExtendParams


@dataclass
class WarpOccupancyMetric:
    vf_simt_id: int
    warp_occupancy: float


@dataclass
class WarpUtilizationMetric:
    simt_block_id: int
    warp_id: int
    tick_start: int
    dur: int
    warp_utilization: float
    core_id: int


class DatabaseManager:
    @staticmethod
    def iter_instrs(core_id: int) -> Iterator[sqlite3.Row]:
        return database_handler.iter_rows(
            """
        SELECT ExecInstrId, ExecInstrName,
               ExtendParams, ExecInstrTickStart,
               ExecInstrTickEnd, ExecInstrCoreId, CoreTypeId
        FROM ExecutedInstructions
        WHERE ExecInstrCoreId=:core_id AND
              (ExecInstrName = 'VF_SIMT' OR ExecInstrName GLOB 'SIMT_*')
        ORDER BY CoreTypeId, ExecInstrTickStart,
                 (ExecInstrName = 'VF_SIMT') DESC, ExecInstrId
        """,
            {"core_id": core_id},
        )

    @staticmethod
    def insert_kernel_metrics(
        warp_occupancy_metrics: List[WarpOccupancyMetric],
        warp_utilization_metrics: List[WarpUtilizationMetric],
    ) -> None:
        database_handler.execute("DELETE FROM SIMTWarpOccupancy")
        database_handler.execute("DELETE FROM SIMTWarpUtilization")
        database_handler.executemany(
            """
        INSERT INTO
            SIMTWarpOccupancy (
                ExecInstrId,
                WarpOccupancy
            )
        VALUES
        (?, ?)
        """,
            [astuple(x) for x in warp_occupancy_metrics],
        )

        database_handler.executemany(
            """
        INSERT INTO
            SIMTWarpUtilization (
                SIMTBlockId,
                WarpId,
                TickStart,
                Duration,
                WarpUtilization,
                CoreId
            )
        VALUES
        (?, ?, ?, ?, ?, ?)
        """,
            [astuple(x) for x in warp_utilization_metrics],
        )


class Ascend950WarpOccupancyAnalyzer(IAnalyzer):
    # Warp occupancy = fraction of available SIMT warps that are active
    # within a VF_SIMT block. For each block, we:
    # 1. Group inner SIMT instructions by recorded warp_id.
    # 2. Per warp: compute utilization from the first available execution mask.
    # 3. Occupancy = min(sum(warp_durations) / block_duration / MAX_WARPS, 1.0)
    def __init__(self) -> None:
        super().__init__()
        self._warp_occupancy_metrics: List[WarpOccupancyMetric] = []
        self._warp_utilization_metrics: List[WarpUtilizationMetric] = []

    @staticmethod
    def get_name() -> str:
        return "ascend950_warp_occupancy"

    def process_single_block(
        self,
        vf_simt: sqlite3.Row,
        simt_block: List[sqlite3.Row],
        block_id: int,
    ) -> None:
        if not simt_block:
            return
        block_start = simt_block[0]["ExecInstrTickStart"]
        block_end = max(instr["ExecInstrTickEnd"] for instr in simt_block)
        if block_end <= block_start:
            return

        warp_instrs: Dict[int, List[Tuple[sqlite3.Row, ExtendParams]]] = defaultdict(list)
        for instr in simt_block:
            params = ExtendParams.parse(instr["ExtendParams"])
            warp_id = params.simt_identity().get("warp_id")
            if warp_id is not None:
                warp_instrs[warp_id].append((instr, params))
        if not warp_instrs:
            return

        warp_ticks = 0
        for warp_id, instrs in warp_instrs.items():
            warp_start = instrs[0][0]["ExecInstrTickStart"]
            warp_end = max(instr["ExecInstrTickEnd"] for instr, _ in instrs)
            duration = warp_end - warp_start
            warp_ticks += duration
            for _, params in instrs:
                mask = params.exec_mask
                if type(mask) is int and 0 <= mask <= 0xFFFFFFFF:
                    utilization = bin(mask).count("1") / 32
                    self._warp_utilization_metrics.append(
                        WarpUtilizationMetric(
                            block_id, warp_id, warp_start, duration, utilization, vf_simt["ExecInstrCoreId"]
                        )
                    )
                    break
        occupancy = min(warp_ticks / (block_end - block_start) / MAX_SIMT_WARPS, 1.0)
        self._warp_occupancy_metrics.append(WarpOccupancyMetric(vf_simt["ExecInstrId"], occupancy))

    def process(self) -> None:
        self.cleanup()
        block_id: int = -1
        for core_id in self.get_active_cores():
            vf_simt = None
            simt_block: List[sqlite3.Row] = []

            for instr in DatabaseManager.iter_instrs(core_id):
                if vf_simt is not None and (
                    instr["CoreTypeId"] != vf_simt["CoreTypeId"] or instr["ExecInstrName"] == "VF_SIMT"
                ):
                    block_id += 1
                    self.process_single_block(vf_simt, simt_block, block_id)
                    simt_block.clear()
                    vf_simt = None
                if instr["ExecInstrName"] == "VF_SIMT":
                    vf_simt = instr
                elif vf_simt is not None and instr["ExecInstrTickEnd"] <= vf_simt["ExecInstrTickEnd"]:
                    simt_block.append(instr)

            if vf_simt is not None:
                block_id += 1
                self.process_single_block(vf_simt, simt_block, block_id)

        DatabaseManager.insert_kernel_metrics(self._warp_occupancy_metrics, self._warp_utilization_metrics)

    def cleanup(self) -> None:
        self._warp_occupancy_metrics.clear()
        self._warp_utilization_metrics.clear()
