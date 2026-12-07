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

import pytest

from npusim.prof.src.backend.analyzers import bubble_analysis_core as core
from npusim.prof.src.common.biprof_enum import ArchName


@pytest.fixture(autouse=True)
def set_v100_arch(monkeypatch):
    monkeypatch.setattr(core.biprof_ctx, "arch", ArchName.V100)


@pytest.mark.parametrize("core_type", ["AIC", "cubecore"])
def test_cube_core_classifies_implicit_mte1_stall(core_type):
    pipelines = {
        core.PIPE_CUBE: [
            core.TraceEvent(name="MAD", ts=0, dur=100),
            core.TraceEvent(name="MAD", ts=700, dur=100),
        ],
        core.PIPE_MTE1: [
            core.TraceEvent(name="LOAD_L1_TO_L0A", ts=100, dur=600),
        ],
    }

    report = core.analyze_pipelines(pipelines, core_id="0", core_type=core_type, total_duration=800)

    assert report.main_pipeline == "CUBE"
    assert len(report.bubbles) == 1
    bubble = report.bubbles[0]
    assert bubble.sub_type == "d_mte2_implicit"
    assert bubble.category == core.BubbleCategory.DATA_STALL.value
    assert bubble.waited_pipeline == "MTE1"


@pytest.mark.parametrize("core_type", ["AIC", "cubecore"])
def test_cube_core_classifies_implicit_fixpipe_handoff(core_type):
    pipelines = {
        core.PIPE_CUBE: [
            core.TraceEvent(name="MAD", ts=0, dur=100),
            core.TraceEvent(name="MAD", ts=700, dur=100),
        ],
        core.PIPE_FIXPIPE: [
            core.TraceEvent(name="FIXP", ts=100, dur=600),
        ],
    }

    report = core.analyze_pipelines(pipelines, core_id="0", core_type=core_type, total_duration=800)

    assert report.main_pipeline == "CUBE"
    assert len(report.bubbles) == 1
    bubble = report.bubbles[0]
    assert bubble.sub_type == "cv_handoff"
    assert bubble.category == core.BubbleCategory.CUBE_VECTOR.value
    assert bubble.waited_pipeline == "FIXPIPE"


@pytest.mark.parametrize("core_type", ["AIV0", "AIV1", "veccore"])
def test_vector_core_populates_mte3_coverage(core_type):
    pipelines = {
        core.PIPE_VECTOR: [
            core.TraceEvent(name="VADD", ts=0, dur=100),
            core.TraceEvent(name="VADD", ts=700, dur=100),
        ],
        core.PIPE_MTE3: [
            core.TraceEvent(name="COPY_UB_TO_OUT", ts=100, dur=600),
        ],
    }

    report = core.analyze_pipelines(pipelines, core_id="0", core_type=core_type, total_duration=800)

    assert report.main_pipeline == "VECTOR"
    assert len(report.bubbles) == 1
    bubble = report.bubbles[0]
    assert bubble.sub_type == "d_mte3_implicit"
    assert bubble.category == core.BubbleCategory.DATA_STALL.value
    assert bubble.waited_pipeline == "MTE3"


@pytest.mark.parametrize("core_type", ["", "UNKNOWN"])
def test_unknown_core_type_does_not_populate_core_specific_coverages(core_type):
    pipelines = {
        core.PIPE_VECTOR: [
            core.TraceEvent(name="VADD", ts=0, dur=100),
            core.TraceEvent(name="VADD", ts=700, dur=100),
        ],
        core.PIPE_MTE1: [core.TraceEvent(name="LOAD_L1_TO_L0A", ts=100, dur=600)],
        core.PIPE_MTE3: [core.TraceEvent(name="COPY_UB_TO_OUT", ts=100, dur=600)],
        core.PIPE_FIXPIPE: [core.TraceEvent(name="FIXP", ts=100, dur=600)],
    }

    report = core.analyze_pipelines(pipelines, core_id="0", core_type=core_type, total_duration=800)

    assert len(report.bubbles) == 1
    assert report.bubbles[0].sub_type == "d_no_overlap"
    assert report.bubbles[0].waited_pipeline is None
