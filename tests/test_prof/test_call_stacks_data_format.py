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

import sqlite3
from contextlib import closing
from pathlib import Path


def test_documented_call_stack_query():
    prof_dir = Path(__file__).resolve().parents[2] / "npusim" / "prof"
    doc = (prof_dir / "docs" / "call_stacks_data_format.md").read_text(encoding="utf-8")
    _, fence, sql = doc.partition("```sql\n")
    assert fence
    query = sql.split("```", 1)[0]

    with closing(sqlite3.connect(":memory:")) as db:
        for name in ("bridge.sql", "analysis.sql"):
            db.executescript((prof_dir / "src" / "sql" / name).read_text(encoding="utf-8"))
        db.executescript("""
            INSERT INTO SourceFiles (SourceFileId, SourceFilePath) VALUES (1, '/src/kernel.cpp');
            INSERT INTO CallFunctions (CallFunctionId, SourceFileId, FunctionName)
            VALUES (2, 1, 'kernel'), (3, NULL, 'callee');
            INSERT INTO CallStacks (CallFunctionId, StackId, StackLevel, CallSiteLine)
            VALUES (3, 3, 2, 42), (2, 3, 1, NULL);
            INSERT INTO CallStackIDs (SourceInstrAddr, CallStackId) VALUES (0, 3);
        """)

        assert db.execute(query, {"pc": 0}).fetchall() == [
            (1, "kernel", "/src/kernel.cpp", None),
            (2, "callee", None, 42),
        ]
        assert db.execute(query, {"pc": 4}).fetchall() == []
