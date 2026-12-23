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

"""Unit tests for the ``-m / --merge-trace`` feature of ``cannsim report``.

Covers:

- :func:`merge_chip` / :func:`merge_all` output structure and pid format
- :func:`discover_chip_tasks` multi-chip and single-chip fallback layout
- :func:`_merge_core_traces` producing both products simultaneously
- ``merge_trace`` trigger conditions (requires ``-n``, single vs multi-chip)
- best-effort: merge failure does not break the report pipeline
- CLI ``-m`` argument parsing
"""

import importlib
import json
import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from npusim.core.report.report_trace_merged import (
    discover_chip_tasks,
    merge_all,
    merge_chip,
    strip_slot,
    _extract_chip_index,
    _extract_kernel_index,
)

report_mod = importlib.import_module("npusim.core.report.report")
main_mod = importlib.import_module("npusim.main")
version_mod = importlib.import_module("npusim.version")
trace_mod = importlib.import_module("npusim.core.report.report_trace_merged")


def _write_helper_db(db_path):
    """Write a minimal valid cannsim_helper contract DB (report input)."""
    import sqlite3

    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path)) as conn:
        with conn:
            conn.execute(
                "CREATE TABLE KernelInfo(KernelInfoAttr VARCHAR(60) NOT NULL, KernelInfoVal VARCHAR(60) NOT NULL)"
            )
            conn.execute("INSERT INTO KernelInfo VALUES ('helper_version', ?)", (version_mod.VERSION,))
            conn.execute("INSERT INTO KernelInfo VALUES ('contract_version', '7')")


# ---------------------------------------------------------------------------
# Test data helpers
# ---------------------------------------------------------------------------


def _make_core_trace(families):
    """Build a minimal per-core trace with process_name metadata per family.

    Includes one X event, one flow (s/f) pair, and ``_SLOT00`` suffixes on
    tid / task_id so slot-stripping can be verified.
    """
    events = []
    for i, fam in enumerate(families):
        events.append(
            {
                "ph": "M",
                "name": "process_name",
                "pid": i,
                "args": {"name": f"{fam}_{i}_SCALAR"},
            }
        )
        events.append(
            {
                "ph": "X",
                "pid": i,
                "tid": f"T{i}_SLOT00",
                "name": "op",
                "ts": i * 10.0,
                "dur": 5.0,
                "args": {"task_id": f"tk{i}_SLOT00"},
            }
        )
    # flow pair within pid 0
    events.append({"ph": "s", "name": "flow", "pid": 0, "tid": "T0", "id": 42, "ts": 1.0, "cat": "f"})
    events.append({"ph": "f", "name": "flow", "pid": 0, "tid": "T0", "id": 42, "ts": 9.0, "cat": "f"})
    return {"displayTimeUnit": "ns", "traceEvents": events}


def _pnames(data):
    """Extract process_name args.name values from a merged trace dict."""
    return [e["args"]["name"] for e in data["traceEvents"] if e.get("ph") == "M" and e.get("name") == "process_name"]


def _sort_indices(data):
    """Map pid -> sort_index from process_sort_index metadata events."""
    return {
        e["pid"]: e["args"]["sort_index"]
        for e in data["traceEvents"]
        if e.get("ph") == "M" and e.get("name") == "process_sort_index"
    }


def _build_multi_chip_layout(root, chips=(0, 1), kernels=(0, 1), cores=(0, 1), families=None):
    """Create a multi-chip / multi-kernel / multi-core directory layout."""
    if families is None:
        families = {0: ["AIC", "AIV0"], 1: ["AIC", "AIV1"]}
    for chip in chips:
        for kern in kernels:
            for core in cores:
                cd = root / f"chip{chip}_result" / "results" / f"kernel_{kern}_reports" / f"core_{core}"
                cd.mkdir(parents=True)
                with open(cd / f"trace_core{core}.json", "w") as f:
                    json.dump(_make_core_trace(families.get(core, ["AIC"])), f)


def _build_single_chip_layout(root, kernels=(0,), cores=(0, 1), families=None):
    """Create a single-card directory layout (no chip*_result wrapper)."""
    if families is None:
        families = {0: ["AIC", "AIV0"], 1: ["AIC", "AIV1"]}
    for kern in kernels:
        for core in cores:
            cd = root / "results" / f"kernel_{kern}_reports" / f"core_{core}"
            cd.mkdir(parents=True)
            with open(cd / f"trace_core{core}.json", "w") as f:
                json.dump(_make_core_trace(families.get(core, ["AIC"])), f)


class DisplayTimeUnitTests(unittest.TestCase):
    def test_merge_chip_uses_first_available_unit(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            self._build_traces(root)
            output = root / "chip0_result" / "merged.json"
            merge_chip(str(root / "chip0_result"), "kernel_0_reports", str(output))
            self.assertEqual(json.loads(output.read_text())["displayTimeUnit"], "ms")

    def test_merge_all_uses_first_available_unit(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            self._build_traces(root)
            output = root / "merged.json"
            merge_all(str(root), str(output))
            self.assertEqual(json.loads(output.read_text())["displayTimeUnit"], "ms")

    def _build_traces(self, root):
        for core in (0, 1):
            core_dir = root / "chip0_result" / "results" / "kernel_0_reports" / f"core_{core}"
            core_dir.mkdir(parents=True)
            trace = _make_core_trace(["AIC"])
            if core == 0:
                trace.pop("displayTimeUnit")
            else:
                trace["displayTimeUnit"] = "ms"
            with open(core_dir / f"trace_core{core}.json", "w") as stream:
                json.dump(trace, stream)


# ---------------------------------------------------------------------------
# merge_chip
# ---------------------------------------------------------------------------


class MergeChipTests(unittest.TestCase):
    def test_output_filename_uses_chip_kernel_indices(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            _build_multi_chip_layout(root, chips=(0,), kernels=(1,), cores=(0,))
            out = str(root / "chip0_result" / "trace_chip0_kernel1.json")
            stats = merge_chip(str(root / "chip0_result"), "kernel_1_reports", out)
            self.assertTrue(Path(out).exists())
            self.assertEqual(stats["num_cores"], 1)

    def test_pid_format_is_core_family(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            _build_multi_chip_layout(root, chips=(0,), kernels=(0,), cores=(0, 1))
            out = str(root / "out.json")
            merge_chip(str(root / "chip0_result"), "kernel_0_reports", out)
            with open(out, encoding="utf-8") as f:
                data = json.load(f)
            for name in _pnames(data):
                self.assertRegex(name, r"^CORE\d+\.(AIC|AIV0|AIV1)$", f"bad pid: {name}")

    def test_merge_reads_every_trace_shard(self):
        """A core split into trace_core0.json + trace_core0_1.json merges both.

        report_path keeps the shard index in the file name when one core's
        trace exceeded --json-max-size; the merge must read every shard,
        not just the first one it finds.
        """
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            _build_multi_chip_layout(root, chips=(0,), kernels=(0,), cores=(0,))
            core_dir = root / "chip0_result" / "results" / "kernel_0_reports" / "core_0"
            shard = {
                "displayTimeUnit": "ns",
                "traceEvents": [{"ph": "X", "name": "only_in_shard_1", "pid": 0, "tid": 0, "ts": 99, "dur": 1}],
            }
            (core_dir / "trace_core0_1.json").write_text(json.dumps(shard))

            out = str(root / "out.json")
            merge_chip(str(root / "chip0_result"), "kernel_0_reports", out)
            with open(out, encoding="utf-8") as f:
                events = json.load(f)["traceEvents"]
            names = [e.get("name") for e in events]
            self.assertEqual(names.count("only_in_shard_1"), 1, "shard 1 events must be merged")
            # Events from the base file must still be present alongside it.
            self.assertGreater(len(events), 1)

    def test_strips_slot_suffix_from_tid_and_task_id(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            _build_multi_chip_layout(root, chips=(0,), kernels=(0,), cores=(0,))
            out = str(root / "out.json")
            merge_chip(str(root / "chip0_result"), "kernel_0_reports", out)
            with open(out, encoding="utf-8") as f:
                data = json.load(f)
            tids = {e.get("tid") for e in data["traceEvents"] if e.get("tid")}
            self.assertFalse(any("_SLOT" in t for t in tids))
            for e in data["traceEvents"]:
                args = e.get("args")
                if isinstance(args, dict) and "task_id" in args:
                    self.assertNotIn("_SLOT", args["task_id"])

    def test_sort_index_contiguous_and_ordered_by_core(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            _build_multi_chip_layout(root, chips=(0,), kernels=(0,), cores=(0, 1, 2))
            out = str(root / "out.json")
            merge_chip(str(root / "chip0_result"), "kernel_0_reports", out)
            with open(out, encoding="utf-8") as f:
                data = json.load(f)
            si = _sort_indices(data)
            vals = sorted(si.values())
            self.assertEqual(vals, list(range(1, len(vals) + 1)))
            # core 0 pids < core 1 pids < core 2 pids
            for i in range(2):
                ci = max(v for k, v in si.items() if k.startswith(f"CORE{i}."))
                ci1 = min(v for k, v in si.items() if k.startswith(f"CORE{i + 1}."))
                self.assertLess(ci, ci1)

    def test_flow_ids_preserved_across_tracks(self):
        """回归 #96：同一条 flow 的 s/f 落在 AIC/AIV 不同轨道时仍能配对。"""
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            trace = {
                "displayTimeUnit": "ns",
                "traceEvents": [
                    {"ph": "M", "name": "process_name", "pid": 0, "args": {"name": "AIC_0"}},
                    {"ph": "M", "name": "process_name", "pid": 1, "args": {"name": "AIV0_0"}},
                    {"ph": "s", "name": "flow", "pid": 0, "tid": "T0", "id": 7, "ts": 1.0},
                    {"ph": "f", "name": "flow", "pid": 1, "tid": "T1", "id": 7, "ts": 9.0},
                ],
            }
            core_dir = root / "chip0_result" / "results" / "kernel_0_reports" / "core_0"
            core_dir.mkdir(parents=True)
            (core_dir / "trace_core0.json").write_text(json.dumps(trace))
            out = str(root / "out.json")
            merge_chip(str(root / "chip0_result"), "kernel_0_reports", out)
            with open(out, encoding="utf-8") as f:
                data = json.load(f)
            flows = [e for e in data["traceEvents"] if e.get("ph") in ("s", "f")]
            self.assertEqual(len(flows), 2)
            self.assertEqual(flows[0]["id"], flows[1]["id"])
            self.assertNotEqual(flows[0]["pid"], flows[1]["pid"])
            self.assertEqual({flows[0]["pid"], flows[1]["pid"]}, {"CORE0.AIC", "CORE0.AIV0"})

    def test_flow_ids_preserved_across_cores(self):
        """回归 #96：FFTS 跨核 flow 的 s/f 位于不同 core 目录时仍能配对。"""
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            for core_idx, (pid, fam, ph) in enumerate(((0, "AIC", "s"), (0, "AIV1", "f"))):
                trace = {
                    "displayTimeUnit": "ns",
                    "traceEvents": [
                        {"ph": "M", "name": "process_name", "pid": pid, "args": {"name": f"{fam}_{pid}"}},
                        {"ph": ph, "name": "flow", "pid": pid, "tid": "T0", "id": 9, "ts": 1.0},
                    ],
                }
                core_dir = root / "chip0_result" / "results" / "kernel_0_reports" / f"core_{core_idx}"
                core_dir.mkdir(parents=True)
                (core_dir / f"trace_core{core_idx}.json").write_text(json.dumps(trace))
            out = str(root / "out.json")
            merge_chip(str(root / "chip0_result"), "kernel_0_reports", out)
            with open(out, encoding="utf-8") as f:
                data = json.load(f)
            flows = [e for e in data["traceEvents"] if e.get("ph") in ("s", "f")]
            self.assertEqual(len(flows), 2)
            self.assertEqual(flows[0]["id"], flows[1]["id"])

    def test_merge_ignores_directories_without_a_numeric_core_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _build_multi_chip_layout(root, chips=(0,), kernels=(0,), cores=(0,))
            chip = root / "chip0_result"
            kernel = chip / "results" / "kernel_0_reports"
            (kernel / "core_backup").mkdir()
            (kernel / "core_0_old").mkdir()
            out = str(root / "out.json")
            stats = merge_chip(str(chip), "kernel_0_reports", out)
            self.assertEqual(stats["num_cores"], 1)
            self.assertGreater(merge_all(str(root), out)["num_events"], 0)

    def test_output_top_level_fields(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            _build_multi_chip_layout(root, chips=(0,), kernels=(0,), cores=(0,))
            out = str(root / "out.json")
            merge_chip(str(root / "chip0_result"), "kernel_0_reports", out)
            with open(out, encoding="utf-8") as f:
                data = json.load(f)
            self.assertEqual(data["displayTimeUnit"], "ns")
            self.assertEqual(data["profilingType"], "op")
            self.assertEqual(data["schemaVersion"], 1)
            self.assertIn("traceEvents", data)

    def test_missing_reports_dir_raises(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            with self.assertRaises(FileNotFoundError):
                merge_chip(str(tmp), "kernel_0_reports", str(Path(tmp) / "x.json"))


class MergeFlowScopeTests(unittest.TestCase):
    def test_merge_all_namespaces_flow_ids_per_chip_and_kernel(self):
        """不同 chip/kernel 的 flow id 不能冲突，但同 chip/kernel 内保持原值。"""
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            _build_multi_chip_layout(root, chips=(0, 1), kernels=(0, 1), cores=(0,))
            out = str(root / "trace_allchips.json")
            merge_all(str(root), out)
            with open(out, encoding="utf-8") as f:
                events = json.load(f)["traceEvents"]
            flows = [e for e in events if e.get("ph") in ("s", "f")]
            pairs = {}
            for e in flows:
                pairs.setdefault(e["id"], []).append(e["pid"])
            # 2 chips x 2 kernels, one flow pair each.
            self.assertEqual(len(pairs), 4)
            for flow_id, pids in pairs.items():
                self.assertEqual(len(pids), 2)
                self.assertTrue(str(flow_id).startswith("CHIP"))
                self.assertTrue(pids[0].rsplit(".", 1)[0] == pids[1].rsplit(".", 1)[0])


# ---------------------------------------------------------------------------
# merge_all
# ---------------------------------------------------------------------------


class MergeAllTests(unittest.TestCase):
    def test_pid_format_is_chip_kernel_core_family(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            _build_multi_chip_layout(root)
            out = str(root / "trace_allchips.json")
            merge_all(str(root), out)
            with open(out, encoding="utf-8") as f:
                data = json.load(f)
            for name in _pnames(data):
                self.assertRegex(
                    name,
                    r"^CHIP\d+\.KERNEL\d+\.CORE\d+\.(AIC|AIV0|AIV1)$",
                    f"bad pid: {name}",
                )

    def test_includes_all_chips_and_kernels(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            _build_multi_chip_layout(root, chips=(0, 1), kernels=(0, 1))
            out = str(root / "trace_allchips.json")
            stats = merge_all(str(root), out)
            with open(out, encoding="utf-8") as f:
                data = json.load(f)
            chips = {p.split(".")[0] for p in _pnames(data)}
            kerns = {p.split(".")[1] for p in _pnames(data)}
            self.assertEqual(chips, {"CHIP0", "CHIP1"})
            self.assertEqual(kerns, {"KERNEL0", "KERNEL1"})
            self.assertEqual(stats["num_tasks"], 4)

    def test_sort_index_chip0_before_chip1(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            _build_multi_chip_layout(root, chips=(0, 1), kernels=(0,))
            out = str(root / "trace_allchips.json")
            merge_all(str(root), out)
            with open(out, encoding="utf-8") as f:
                data = json.load(f)
            si = _sort_indices(data)
            c0_max = max(v for k, v in si.items() if k.startswith("CHIP0."))
            c1_min = min(v for k, v in si.items() if k.startswith("CHIP1."))
            self.assertLess(c0_max, c1_min)

    def test_event_count_equals_sum_of_merge_chip(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            _build_multi_chip_layout(root, chips=(0, 1), kernels=(0, 1))
            out_all = str(root / "trace_allchips.json")
            stats_all = merge_all(str(root), out_all)
            total = 0
            for chip in (0, 1):
                for kern in (0, 1):
                    co = str(root / f"c{chip}k{kern}.json")
                    s = merge_chip(
                        str(root / f"chip{chip}_result"),
                        f"kernel_{kern}_reports",
                        co,
                    )
                    total += s["num_events"]
            self.assertEqual(stats_all["num_events"], total)

    def test_single_chip_fallback_uses_chip0(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            _build_single_chip_layout(root)
            out = str(root / "trace_allchips.json")
            merge_all(str(root), out)
            with open(out, encoding="utf-8") as f:
                data = json.load(f)
            for name in _pnames(data):
                self.assertTrue(name.startswith("CHIP0.KERNEL0."))

    def test_empty_dir_raises(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            with self.assertRaises(FileNotFoundError):
                merge_all(str(tmp), str(Path(tmp) / "x.json"))


# ---------------------------------------------------------------------------
# discover_chip_tasks
# ---------------------------------------------------------------------------


class DiscoverChipTasksTests(unittest.TestCase):
    def test_multi_chip_finds_all_chip_kernel_pairs(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            _build_multi_chip_layout(root, chips=(0, 1), kernels=(0, 1))
            tasks = discover_chip_tasks(str(root))
            self.assertEqual(len(tasks), 4)
            out_names = {Path(t[2]).name for t in tasks}
            self.assertEqual(
                out_names,
                {
                    "trace_chip0_kernel0.json",
                    "trace_chip0_kernel1.json",
                    "trace_chip1_kernel0.json",
                    "trace_chip1_kernel1.json",
                },
            )

    def test_single_chip_fallback(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            _build_single_chip_layout(root, kernels=(0,))
            tasks = discover_chip_tasks(str(root))
            self.assertEqual(len(tasks), 1)
            chip_dir, kernel_dir, out_path = tasks[0]
            self.assertEqual(Path(out_path).name, "trace_chip0_kernel0.json")

    def test_empty_dir_returns_empty_list(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            self.assertEqual(discover_chip_tasks(str(tmp)), [])

    def test_extract_chip_index(self):
        self.assertEqual(_extract_chip_index("/x/chip0_result"), 0)
        self.assertEqual(_extract_chip_index("/x/chip12_result"), 12)
        self.assertEqual(_extract_chip_index("/x"), 0)

    def test_extract_kernel_index(self):
        self.assertEqual(_extract_kernel_index("kernel_0_reports"), 0)
        self.assertEqual(_extract_kernel_index("kernel_7_reports"), 7)
        self.assertEqual(_extract_kernel_index("foo_reports"), 0)

    def test_extract_kernel_index_prof_demo_uses_launch_id(self):
        # prof_demo 目录名 kernel_<launch>_<kernel_name>_reports：取 launch id，
        # 否则同一 chip 下多个 kernel 会全部塌缩到 0 并互相覆盖产物。
        self.assertEqual(_extract_kernel_index("kernel_0003_entry_kernel_400_reports"), 3)
        self.assertEqual(_extract_kernel_index("kernel_0012_foo_reports"), 12)

    def test_extract_kernel_index_db_stem_uses_launch_id(self):
        # 契约 DB stem 命名 <launch_id>_<kernel>_reports：用前导 launch id
        # 作索引，保证同一 chip 内不同 kernel 的缓存键与产物名不冲突。
        self.assertEqual(_extract_kernel_index("0000_entry_kernel_400_reports"), 0)
        self.assertEqual(_extract_kernel_index("0003_entry_kernel_20_reports"), 3)
        self.assertEqual(_extract_kernel_index("12_foo_reports"), 12)

    def test_strip_slot_keeps_non_string_values(self):
        # BiProfRunner 真实 trace 的 tid 为 int：不做 _SLOT 剥离，原样保留。
        self.assertEqual(strip_slot(12), 12)
        self.assertEqual(strip_slot(0), 0)
        self.assertEqual(strip_slot(None), None)
        self.assertEqual(strip_slot("SCALAR_LDST_SLOT00"), "SCALAR_LDST")


# ---------------------------------------------------------------------------
# Realistic BiProfRunner trace format (int tid / int flow id, DB-stem
# kernel dir names, pids without process_name metadata)
# ---------------------------------------------------------------------------


def _make_realistic_core_trace():
    """Events shaped like real BiProfRunner trace_coreN.json output."""
    return {
        "displayTimeUnit": "ns",
        "traceEvents": [
            {"ph": "M", "name": "process_name", "pid": 0, "tid": 0, "args": {"name": "AIC_MAIN"}},
            {"ph": "M", "name": "thread_name", "pid": 0, "tid": 2, "args": {"name": "SCALAR_LDST_SLOT00"}},
            {
                "ph": "X",
                "name": "instr",
                "pid": 0,
                "tid": 2,
                "ts": 1,
                "dur": 5,
                "args": {"task_id": "SCALAR_LDST_SLOT00"},
            },
            {"ph": "s", "name": "flow", "pid": 0, "tid": 2, "id": 7},
            {"ph": "f", "name": "flow", "pid": 0, "tid": 3, "id": 7},
            # pid 9 has no process_name metadata -> must fall back to
            # UNKNOWN family without crashing on the sort index lookup.
            {"ph": "X", "name": "other", "pid": 9, "tid": 4, "ts": 2, "dur": 3, "args": {"task_id": "MTE1_SLOT01"}},
        ],
    }


class MergeRealisticTraceTests(unittest.TestCase):
    """Regression: -m merge on real traces (int tid crashed re.sub before)."""

    KERNEL_DIRS = ("0000_entry_kernel_400_reports", "0003_entry_kernel_20_reports")

    @staticmethod
    def _seed(root: Path):
        for kernel in MergeRealisticTraceTests.KERNEL_DIRS:
            core_dir = root / "chip0_result" / "results" / kernel / "core_0"
            core_dir.mkdir(parents=True)
            (core_dir / "trace_core0.json").write_text(json.dumps(_make_realistic_core_trace()))
        return root / "chip0_result"

    def test_merge_chip_keeps_int_tid_and_handles_unknown_family(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            chip_dir = self._seed(Path(tmp))
            out = Path(tmp) / "merged.json"
            stats = merge_chip(str(chip_dir), self.KERNEL_DIRS[0], str(out))

            self.assertEqual(stats["num_cores"], 1)
            events = json.loads(out.read_text())["traceEvents"]
            instr = [e for e in events if e.get("name") == "instr"][0]
            # int tid 原样保留（仅字符串做 _SLOT 剥离）
            self.assertEqual(instr["tid"], 2)
            # 字符串 task_id 剥离 _SLOT 后缀
            self.assertEqual(instr["args"]["task_id"], "SCALAR_LDST")
            # pid 重映射为合并格式
            self.assertEqual(instr["pid"], "CORE0.AIC")
            # merge_chip 内 flow id 原样保留，s/f 仍相等（同 chip DB 内唯一）
            flows = [e for e in events if e.get("ph") in ("s", "f")]
            self.assertTrue(all(isinstance(e["id"], int) for e in flows))
            self.assertEqual(flows[0]["id"], flows[1]["id"])
            # 无 process_name 元数据的 pid 回退 UNKNOWN，且拥有合法 sort index
            unknown_meta = [
                e for e in events if e.get("pid") == "CORE0.UNKNOWN" and e.get("name") == "process_sort_index"
            ]
            self.assertEqual(len(unknown_meta), 1)
            self.assertIsInstance(unknown_meta[0]["args"]["sort_index"], int)

    def test_merge_all_distinct_kernel_outputs_no_collision(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            self._seed(root)
            report_mod._merge_core_traces(root)

            # launch id 作 kernel 索引：两个 kernel 产物不互相覆盖
            self.assertTrue((root / "chip0_result" / "trace_chip0_kernel0.json").exists())
            self.assertTrue((root / "chip0_result" / "trace_chip0_kernel3.json").exists())
            self.assertTrue((root / "trace_allchips.json").exists())
            events = json.loads((root / "trace_allchips.json").read_text())["traceEvents"]
            pids = {e["pid"] for e in events if isinstance(e.get("pid"), str)}
            self.assertIn("CHIP0.KERNEL0.CORE0.AIC", pids)
            self.assertIn("CHIP0.KERNEL3.CORE0.AIC", pids)
            self.assertIn("CHIP0.KERNEL0.CORE0.UNKNOWN", pids)


# ---------------------------------------------------------------------------
# _merge_core_traces (orchestration)
# ---------------------------------------------------------------------------


class MergeCoreTracesTests(unittest.TestCase):
    def test_produces_both_per_chip_and_global_outputs(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            _build_multi_chip_layout(root, chips=(0, 1), kernels=(0,))
            report_mod._merge_core_traces(root)
            for chip in (0, 1):
                self.assertTrue((root / f"chip{chip}_result" / f"trace_chip{chip}_kernel0.json").exists())
            self.assertTrue((root / "trace_allchips.json").exists())

    def test_empty_dir_warns_and_no_crash(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            report_mod._merge_core_traces(Path(tmp))
            self.assertFalse((Path(tmp) / "trace_allchips.json").exists())

    def test_single_chip_produces_both_outputs(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            _build_single_chip_layout(root)
            report_mod._merge_core_traces(root)
            self.assertTrue((root / "trace_chip0_kernel0.json").exists())
            self.assertTrue((root / "trace_allchips.json").exists())


# ---------------------------------------------------------------------------
# merge_trace trigger conditions in generate_report / report
# ---------------------------------------------------------------------------


class _BiProfSuccessChain:
    """Stub chain that reports success without running BiProfRunner."""

    def execute(self, biprof_args, export_abs, output_abs, core_ids, **_kwargs):
        return ("BiProfRunner module", True)


class MergeTraceTriggerTests(unittest.TestCase):
    def _make_export_with_trace(self, tmp):
        """Create a single-card export dir with a pre-placed trace file.

        The trace is placed in the post-BiProfRunner layout
        (``output/results/kernel_0_reports/core_0/trace_core0.json``) so
        that ``_merge_core_traces`` can discover it.  The stubbed
        BiProfRunner chain skips actual report generation, so we seed the
        expected output structure directly.
        """
        export_dir = Path(tmp) / "export"
        output_dir = Path(tmp) / "report"
        (export_dir).mkdir()
        _write_helper_db(export_dir / "record" / "0000_kernel.db")
        core_dir = output_dir / "results" / "kernel_0_reports" / "core_0"
        core_dir.mkdir(parents=True)
        (core_dir / "trace_core0.json").write_text(json.dumps(_make_core_trace(["AIC"])), encoding="utf-8")
        return export_dir, output_dir

    def test_single_chip_merge_trace_with_core_id_triggers_merge(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            export_dir, output_dir = self._make_export_with_trace(tmp)
            with patch.object(report_mod, "_REPORT_CHAIN", _BiProfSuccessChain()):
                ok = report_mod.generate_report(
                    export=str(export_dir),
                    output=str(output_dir),
                    core_id="0",
                    merge_trace=True,
                )
            self.assertTrue(ok)
            self.assertTrue((output_dir / "trace_allchips.json").exists())
            self.assertTrue((output_dir / "trace_chip0_kernel0.json").exists())

    def test_merge_trace_without_core_id_does_not_merge(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            export_dir, output_dir = self._make_export_with_trace(tmp)
            with patch.object(report_mod, "_REPORT_CHAIN", _BiProfSuccessChain()):
                ok = report_mod.generate_report(
                    export=str(export_dir),
                    output=str(output_dir),
                    core_id=None,
                    merge_trace=True,
                )
            self.assertTrue(ok)
            self.assertFalse((output_dir / "trace_allchips.json").exists())

    def test_no_merge_trace_does_not_merge(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            export_dir, output_dir = self._make_export_with_trace(tmp)
            with patch.object(report_mod, "_REPORT_CHAIN", _BiProfSuccessChain()):
                ok = report_mod.generate_report(
                    export=str(export_dir),
                    output=str(output_dir),
                    core_id="0",
                    merge_trace=False,
                )
            self.assertTrue(ok)
            self.assertFalse((output_dir / "trace_allchips.json").exists())

    def test_multi_chip_merge_trace_triggers_global_merge(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            export_dir = root / "export"
            output_dir = root / "report"
            export_dir.mkdir()
            (export_dir / "chip0_instr.bin").write_bytes(b"")
            (export_dir / "chip1_instr.bin").write_bytes(b"")
            # 旧多卡 instr.bin 路径需要配对的 chip{N}.db 契约 DB
            _write_helper_db(export_dir / "chip0.db")
            _write_helper_db(export_dir / "chip1.db")
            # pre-place traces in the post-BiProfRunner layout
            for chip in (0, 1):
                cd = output_dir / f"chip{chip}_result" / "results" / "kernel_0_reports" / "core_0"
                cd.mkdir(parents=True)
                (cd / "trace_core0.json").write_text(json.dumps(_make_core_trace(["AIC"])), encoding="utf-8")

            with patch.object(report_mod, "_REPORT_CHAIN", _BiProfSuccessChain()):
                ok = report_mod.report(
                    export=str(export_dir),
                    output=str(output_dir),
                    core_id="0",
                    merge_trace=True,
                )
            self.assertTrue(ok)
            self.assertTrue((output_dir / "trace_allchips.json").exists())
            for chip in (0, 1):
                self.assertTrue((output_dir / f"chip{chip}_result" / f"trace_chip{chip}_kernel0.json").exists())

    def test_multi_chip_merge_trace_without_core_id_no_merge(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            export_dir = root / "export"
            output_dir = root / "report"
            export_dir.mkdir()
            (export_dir / "chip0_instr.bin").write_bytes(b"")
            (export_dir / "chip1_instr.bin").write_bytes(b"")
            _write_helper_db(export_dir / "chip0.db")
            _write_helper_db(export_dir / "chip1.db")
            with patch.object(report_mod, "_REPORT_CHAIN", _BiProfSuccessChain()):
                ok = report_mod.report(
                    export=str(export_dir),
                    output=str(output_dir),
                    core_id=None,
                    merge_trace=True,
                )
            self.assertTrue(ok)
            self.assertFalse((output_dir / "trace_allchips.json").exists())


# ---------------------------------------------------------------------------
# CLI -m argument parsing
# ---------------------------------------------------------------------------


class CLIArgumentTests(unittest.TestCase):
    def test_m_flag_sets_merge_trace_true(self):
        parser = main_mod.setup_parser()
        args = parser.parse_args(["report", "-e", "./out", "-n", "all", "-m"])
        self.assertTrue(args.merge_trace)

    def test_long_flag_sets_merge_trace_true(self):
        parser = main_mod.setup_parser()
        args = parser.parse_args(["report", "-e", "./out", "-n", "all", "--merge-trace"])
        self.assertTrue(args.merge_trace)

    def test_default_merge_trace_false(self):
        parser = main_mod.setup_parser()
        args = parser.parse_args(["report", "-e", "./out", "-n", "all"])
        self.assertFalse(args.merge_trace)

    def test_merge_trace_forwarded_to_report_function(self):
        """Verify handle_report_command passes merge_trace through."""
        with patch.object(main_mod, "report", return_value=True) as mock_report:
            parser = main_mod.setup_parser()
            args = parser.parse_args(["report", "-e", "./out", "-n", "all", "-m"])
            main_mod.handle_report_command(args)
            _args, kwargs = mock_report.call_args
            self.assertTrue(kwargs.get("merge_trace"))


if __name__ == "__main__":
    unittest.main()


class MergeProfDemoLayoutTests(unittest.TestCase):
    """Regression for prof_demo ``kernel_<launch>_<name>_reports`` layout.

    Every kernel used to collapse to index 0, so per-kernel merged outputs
    overwrote each other and the global trace labelled every kernel as
    KERNEL0.
    """

    KERNEL_DIRS = (
        "kernel_0003_entry_kernel_400_reports",
        "kernel_0004_entry_kernel_500_reports",
    )

    @staticmethod
    def _seed(root: Path):
        for kernel in MergeProfDemoLayoutTests.KERNEL_DIRS:
            core_dir = root / "chip0_result" / "results" / kernel / "core_0"
            core_dir.mkdir(parents=True)
            (core_dir / "trace_core0.json").write_text(json.dumps(_make_realistic_core_trace()))
        return root / "chip0_result"

    def test_discover_tasks_uses_launch_id_as_kernel_index(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            self._seed(Path(tmp))
            tasks = discover_chip_tasks(tmp)
            out_names = sorted(Path(task[2]).name for task in tasks)
            self.assertEqual(out_names, ["trace_chip0_kernel3.json", "trace_chip0_kernel4.json"])

    def test_merge_keeps_every_prof_demo_kernel(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            self._seed(root)
            report_mod._merge_core_traces(root)

            self.assertTrue((root / "chip0_result" / "trace_chip0_kernel3.json").exists())
            self.assertTrue((root / "chip0_result" / "trace_chip0_kernel4.json").exists())
            events = json.loads((root / "trace_allchips.json").read_text())["traceEvents"]
            pids = {e["pid"] for e in events if isinstance(e.get("pid"), str)}
            self.assertIn("CHIP0.KERNEL3.CORE0.AIC", pids)
            self.assertIn("CHIP0.KERNEL4.CORE0.AIC", pids)


class KernelOutputCollisionTests(unittest.TestCase):
    """Unexportable kernel dir names must not silently overwrite each other."""

    @staticmethod
    def _seed(root: Path, names):
        for name in names:
            core_dir = root / "chip0_result" / "results" / name / "core_0"
            core_dir.mkdir(parents=True)
            (core_dir / "trace_core0.json").write_text(json.dumps(_make_realistic_core_trace()))

    @staticmethod
    def _rename_instruction(trace, name):
        for event in trace["traceEvents"]:
            if event.get("name") == "instr":
                event["name"] = name

    def test_unparsable_names_get_distinct_outputs(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            self._seed(root, ("alpha_reports", "beta_reports"))
            tasks = discover_chip_tasks(str(root))
            out_names = sorted(Path(task[2]).name for task in tasks)
            self.assertEqual(len(out_names), 2)
            self.assertEqual(len(set(out_names)), 2)
            self.assertIn("trace_chip0_kernel0.json", out_names)
            self.assertIn("trace_chip0_kernel0_2.json", out_names)

    def test_global_merge_preserves_colliding_kernel_traces(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            for name in ("alpha", "beta"):
                core = root / "chip0_result" / "results" / f"kernel_0000_{name}_reports" / "core_0"
                core.mkdir(parents=True)
                trace = _make_realistic_core_trace()
                self._rename_instruction(trace, name)
                (core / "trace_core0.json").write_text(json.dumps(trace))

            report_mod._merge_core_traces(root)
            events = json.loads((root / "trace_allchips.json").read_text())["traceEvents"]
            instructions = [(e["name"], e["pid"]) for e in events if e.get("name") in ("alpha", "beta")]
            self.assertCountEqual(
                instructions, [("alpha", "CHIP0.KERNEL0.CORE0.AIC"), ("beta", "CHIP0.KERNEL0_2.CORE0.AIC")]
            )
            self.assertEqual(len({e["id"] for e in events if e.get("ph") == "s"}), 2)

    def test_global_merge_orders_real_reports_by_launch_and_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results = root / "chip0_result" / "results"
            names = ("kernel_2_beta_reports", "kernel_10_reports", "kernel_2_alpha_reports")
            self._seed(root, names)
            for name in names:
                trace_path = results / name / "core_0" / "trace_core0.json"
                trace = json.loads(trace_path.read_text())
                self._rename_instruction(trace, name)
                trace_path.write_text(json.dumps(trace))

            listdir = os.listdir

            def list_report_dirs(path):
                return list(names) if Path(path) == results else listdir(path)

            out = root / "trace_allchips.json"
            with patch.object(trace_mod.os, "listdir", side_effect=list_report_dirs):
                self.assertEqual(merge_all(str(root), str(out))["num_tasks"], 3)

            events = json.loads(out.read_text())["traceEvents"]
            instructions = [(event["name"], event["pid"]) for event in events if event.get("name") in names]
            self.assertEqual(
                instructions,
                [
                    ("kernel_2_alpha_reports", "CHIP0.KERNEL2.CORE0.AIC"),
                    ("kernel_2_beta_reports", "CHIP0.KERNEL2_2.CORE0.AIC"),
                    ("kernel_10_reports", "CHIP0.KERNEL10.CORE0.AIC"),
                ],
            )
