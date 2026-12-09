#!/usr/bin/env python3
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
from typing import Any, List, Tuple

from npusim.prof_demo.config import config


def asdict_nocopy(obj, cond=lambda x: True):
    if hasattr(obj, "__dict__"):
        return {key: asdict_nocopy(value, cond) for key, value in obj.__dict__.items() if cond(value)}
    return obj


def decompose_instr_id(composite_id):
    """Low 32 bits of the composite ExecInstrId (core/core-type bits dropped)."""
    return composite_id & ((1 << 32) - 1)


def get_tick_to_us_coeff():
    from npusim.prof_demo.database import database_handler

    # Chrome Trace timestamps are always microseconds. Legacy ticks mode
    # treats one tick as one ns while retaining displayTimeUnit="ns".
    return 0.001 if config.no_ticks_to_ns else 0.001 / float(database_handler.get_frequency_ghz())


class ChromeTracingUtils:
    @staticmethod
    def percents_or_none(value):
        return None if value is None else f"{value}%"

    @staticmethod
    def round_or_none(value, ndigits):
        return None if value is None else float(round(value, ndigits))


def get_dma_instruction_attrs(instr: Any) -> List[Tuple[str, Any]]:
    return [
        ("burst_number", instr["DmaMovSimpleBurstNumber"]),
        ("burst_length_bytes", instr["DmaMovSimpleBurstLength"]),
        ("src_stride_bytes", instr["DmaMovSimpleSrcStride"]),
        ("dst_stride_bytes", instr["DmaMovSimpleDstStride"]),
        ("sub_block_id", instr["DmaMovSubBlockId"]),
        ("n", instr["DmaMovMultiN"]),
        ("d", instr["DmaMovMultiD"]),
        ("m_start_pos_bytes", instr["DmaMovLoad2dMStartPos"]),
        ("k_start_pos_bytes", instr["DmaMovLoad2dKStartPos"]),
        ("m_step_bytes", instr["DmaMovLoad2dMStep"]),
        ("k_step_bytes", instr["DmaMovLoad2dKStep"]),
        ("m_step_3d_elements", instr["DmaMovLoad3dMStep"]),
        ("k_step_3d_elements", instr["DmaMovLoad3dKStep"]),
        ("dst", instr["DmaMovLoad3dDst"]),
        ("loop0_size", instr["DmaMovNdDmaLoop0Size"]),
        ("loop1_size", instr["DmaMovNdDmaLoop1Size"]),
        ("loop2_size", instr["DmaMovNdDmaLoop2Size"]),
        ("loop3_size", instr["DmaMovNdDmaLoop3Size"]),
        ("loop4_size", instr["DmaMovNdDmaLoop4Size"]),
        ("loop0_lp_size", instr["DmaMovNdDmaLoop0LpSize"]),
        ("loop0_rp_size", instr["DmaMovNdDmaLoop0RpSize"]),
        ("processed_bytes", instr["DmaProcessedBytes"]),
        ("memory_traffic_gb_sec", instr["DmaMemoryTraffic"]),
    ]


def get_cube_instruction_attrs(instr: Any, *, include_addresses: bool = False) -> List[Tuple[str, Any]]:
    instr_attrs = [
        ("matrix_dim_m", instr["MmadM"]),
        ("matrix_dim_n", instr["MmadN"]),
        ("matrix_dim_k", instr["MmadK"]),
        ("matrix_a_dtype", instr["MatrixADtype"]),
        ("matrix_b_dtype", instr["MatrixBDtype"]),
        ("matrix_c_dtype", instr["MatrixCDtype"]),
        ("enabled_mode", instr["EnabledMode"]),
    ]
    if include_addresses:
        for name, column in (
            ("matrix_a_l0a_address", "MatrixAL0AAddress"),
            ("matrix_b_l0b_address", "MatrixBL0BAddress"),
            ("matrix_c_address", "MatrixCAddress"),
        ):
            value = instr[column]
            instr_attrs.append((name, hex(value) if value is not None else None))

    instr_attrs.extend(
        [
            ("matrix_c_in_bias_table_buf", instr["MatrixCInBiasTableBuffer"]),
            ("hw_checks_unit_flag", instr["HwChecksUnitFlag"]),
            ("hw_sets_unit_flag", instr["HwSetsUnitFlag"]),
            ("gemv_mode_enable", instr["GEMVModeEnable"]),
            ("matrix_c_init_val", instr["MatrixCInitVal"]),
            ("matrix_a_processed_bytes", instr["MatrixAProcessedBytes"]),
            ("matrix_b_processed_bytes", instr["MatrixBProcessedBytes"]),
            ("matrix_c_processed_bytes", instr["MatrixCProcessedBytes"]),
        ]
    )
    return instr_attrs


def get_fixp_instruction_attrs(instr: Any) -> List[Tuple[str, Any]]:
    target_ubs = None
    if instr["FixpDstUBMask"] == 0b01:
        target_ubs = "0"
    elif instr["FixpDstUBMask"] == 0b10:
        target_ubs = "1"
    elif instr["FixpDstUBMask"] == 0b11:
        target_ubs = "0, 1"

    return [
        ("matrix_dim_m", instr["FixpM"]),
        ("matrix_dim_n", instr["FixpN"]),
        ("l2_cache_ctrl_mode", instr["FixpL2CacheCtrlMode"]),
        ("hw_checks_unit_flag", instr["FixpHwChecksUnitFlag"]),
        ("hw_sets_unit_flag", instr["FixpHwSetsUnitFlag"]),
        ("pre_quant_mode", instr["FixpPreQuantMode"]),
        ("pre_relu_mode", instr["FixpPreReluMode"]),
        ("pre_clip_relu_mode", instr["FixpPreClipReluMode"]),
        ("f32_channel_split_enable", instr["FixpF32ChannelSplitEnable"]),
        ("post_clip_relu_mode", instr["FixpPostClipReluMode"]),
        ("post_relu_mode", instr["FixpPostReluMode"]),
        ("nz2nd_enable", instr["FixpNZ2NDEnable"]),
        ("nz2dn_enable", instr["FixpNZ2DNEnable"]),
        ("c0_padding_enable", instr["FixpC0PaddingEnable"]),
        ("dst_mode", instr["FixpDstMode"]),
        ("target_ubs", target_ubs),
        ("processed_bytes", instr["FixpProcessedBytes"]),
    ]


def get_vf_instruction_attrs(instr: Any) -> List[Tuple[str, Any]]:
    instr_attrs = []
    if instr["Name"] in ["VF", "VFI"]:
        instr_attrs.extend(
            [
                ("scalar_ipc", ChromeTracingUtils.round_or_none(instr["VFScalarIPC"], 5)),
                ("exec_ipc", ChromeTracingUtils.round_or_none(instr["VFExecIPC"], 5)),
                ("load_store_ipc", ChromeTracingUtils.round_or_none(instr["VFLdStIPC"], 5)),
            ]
        )
    elif instr["Name"] == "VF_SIMT":
        instr_attrs.extend(
            [
                ("exec_ipc", ChromeTracingUtils.round_or_none(instr["VFSimtExecIPC"], 5)),
                ("load_store_ipc", ChromeTracingUtils.round_or_none(instr["VFSimtLdStIPC"], 5)),
                ("branch_ipc", ChromeTracingUtils.round_or_none(instr["VFSimtBranchIPC"], 5)),
            ]
        )
    return instr_attrs
