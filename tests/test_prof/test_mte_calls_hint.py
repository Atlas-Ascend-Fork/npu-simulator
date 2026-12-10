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

"""Regression coverage for contract recordings with empty display parameters."""

import sqlite3

import pytest

from npusim.prof.src.backend.hints.mte_calls_hint import MTECallsHint


def instruction(**changes):
    values = dict(
        PC=256,
        CallStackId=None,
        InstrName="MOV_SRC_TO_DST_ALIGNv2",
        InstrParams="",
        RelTime=0.8,
        ExecutionCount=64,
        ProcessedBytes=32,
    )
    values.update(changes)
    with sqlite3.connect(":memory:") as connection:
        connection.row_factory = sqlite3.Row
        return connection.execute("SELECT " + ", ".join(f":{key} AS {key}" for key in values), values).fetchone()


@pytest.mark.parametrize("params", ["", None, "Src: GM, Dst: UB", "unrelated display text"])
def test_copy_hint_uses_dma_metrics_without_display_parameters(params):
    hints = MTECallsHint().process({None: [instruction(InstrParams=params)]})
    assert len(hints) == 1
    assert hints[0].targets[0].pc == 256
    assert "Inefficient memory copying" in hints[0].hint_text


@pytest.mark.parametrize(
    "changes, expected",
    [
        ({"ExecutionCount": 15}, False),
        ({"ExecutionCount": 16}, True),
        ({"ProcessedBytes": 1024}, True),
        ({"ProcessedBytes": 1023.9999}, True),
        ({"ProcessedBytes": 1024.0}, True),
        ({"ProcessedBytes": 1024.0001}, False),
        ({"ProcessedBytes": 2048}, False),
        ({"ProcessedBytes": None}, False),
        ({"ProcessedBytes": 0}, False),
        ({"ProcessedBytes": -1}, False),
        ({"RelTime": 0.499}, False),
        ({"RelTime": 0.5}, True),
        ({"RelTime": None}, False),
        ({"InstrName": "RV_VADD"}, False),
        ({"InstrName": "MOV_XD_XN", "ProcessedBytes": None}, False),
    ],
)
def test_copy_hint_thresholds_and_missing_metrics(changes, expected):
    assert MTECallsHint().instruction_condition(instruction(**changes)) is expected


def test_copy_hint_compares_average_bytes_without_truncation():
    with sqlite3.connect(":memory:") as connection:
        connection.execute("CREATE TABLE DmaMovProcessedBytes (ProcessedBytes INTEGER)")
        connection.executemany("INSERT INTO DmaMovProcessedBytes VALUES (?)", [(1024,)] * 63 + [(1056,)])
        average = connection.execute("SELECT AVG(ProcessedBytes) FROM DmaMovProcessedBytes").fetchone()[0]
    assert average == 1024.5
    assert not MTECallsHint().instruction_condition(instruction(ProcessedBytes=average))


def test_missing_bytes_does_not_prevent_later_copy_hint():
    hints = MTECallsHint().process({None: [instruction(ProcessedBytes=None), instruction(PC=512)]})
    assert [item.targets[0].pc for item in hints] == [512]
