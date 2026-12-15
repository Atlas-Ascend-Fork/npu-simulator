# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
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

"""Shared fixtures for report generation and report path tests."""

import sqlite3
from contextlib import closing
from pathlib import Path

from npusim.version import VERSION


def write_helper_db(export_dir: Path) -> Path:
    """Create the minimal record database expected by report generation."""
    record_dir = export_dir / "record"
    record_dir.mkdir(parents=True, exist_ok=True)
    db_path = record_dir / "0000_kernel.db"
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("""
            CREATE TABLE KernelInfo(
                KernelInfoAttr VARCHAR(60) NOT NULL,
                KernelInfoVal VARCHAR(60) NOT NULL
            )
        """)
        conn.execute("INSERT INTO KernelInfo VALUES ('helper_version', ?)", (VERSION,))
        conn.execute("INSERT INTO KernelInfo VALUES ('contract_version', '7')")
    return db_path


class BiProfSuccessChain:
    """Stub a successful BiProf report run."""

    @staticmethod
    def execute(biprof_args, export_abs, output_abs, core_ids):
        return ("BiProfRunner module", True)
