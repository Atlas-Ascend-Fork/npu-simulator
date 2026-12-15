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

"""Parity, deduplication, and multi-block scaling tests for UB/GM cross-core race detection."""

import random
import time
import unittest
from typing import Any, Dict, List, Optional, Tuple

from npusim.core.report.detections.data_race_detection import (
    CrossCoreSyncEvent,
    GmEvent,
    IntraBlockSyncEvent,
    Interval,
    RwEvent,
    _build_veccore_independent_ub_pairs,
    _cross_core_race_rule,
    _is_cube_fixpipe_ub_write,
    _ub_cross_core_race_rule,
    _ub_sub_label,
    _ub_subcore_id,
    build_cross_core_vc,
    build_ub_cross_core_vc,
    detect_gm_cross_core_races,
    detect_ub_cross_core_races,
)
from npusim.core.report.detections.vector_clock import (
    has_happens_before_relation,
    signal_acquire,
    signal_store,
    update_logic_time,
)

_SUB_NAMES = {0: "cubecore0", 1: "veccore0", 2: "veccore1"}


def _make_ub_ev(
    kind: str,
    core: int,
    sub: int,
    tick: int,
    instr_id: int,
    addr: int,
    size: int = 64,
    buf_kind: str = "ub",
    instr_name: str = "TEST_OP",
    line_no: Optional[int] = None,
) -> RwEvent:
    fname = f"core{core}.{_SUB_NAMES.get(sub, f'sub{sub}')}.ub.{'wr' if kind == 'WRITE' else 'rd'}_log.dump"
    lno = tick if line_no is None else line_no
    return RwEvent(
        kind=kind,
        core=core,
        sub=sub,
        tick=tick,
        pc=0x1000 + (instr_id & 0xFF),
        instr_id=instr_id,
        addr=addr,
        size=size,
        instr_name=instr_name,
        buf_kind=buf_kind,
        file=fname,
        line_no=lno,
        file_order=lno,
        raw=f"test {kind} core{core} sub{sub} id={instr_id}",
    )


def _ref_build_block_timeline(
    block_id: int,
    ub_events: List[RwEvent],
    sync_events: List[IntraBlockSyncEvent],
) -> List[Tuple[int, str, Any]]:
    """Build per-block timeline via O(N) full scan to match pre-optimization O(B * N) reference."""
    timeline: List[Tuple[int, str, Any]] = [(ev.tick, "UB", ev) for ev in ub_events if ev.core == block_id]
    timeline.extend((ev.tick, "SYNC", ev) for ev in sync_events if ev.core == block_id)
    timeline.sort(key=lambda t: (t[0], 0 if t[1] == "UB" else 1))
    return timeline


def _ref_step_ub_vc(
    ev: RwEvent,
    vc: Dict[int, List[int]],
    idx: Dict[int, int],
    vt_map: Dict[Tuple[int, int, int], List[int]],
) -> None:
    sub = _ub_subcore_id(ev)
    vc_sub = vc.get(sub)
    sub_idx = idx.get(sub)
    if vc_sub is None or sub_idx is None:
        return
    update_logic_time(vc_sub, sub_idx)
    vt_map[(ev.core, sub, ev.instr_id)] = list(vc_sub)


def _ref_step_sync_vc(
    ev: IntraBlockSyncEvent,
    vc: Dict[int, List[int]],
    idx: Dict[int, int],
    signal: Dict[int, Dict[int, List[int]]],
) -> None:
    vc_sub = vc.get(ev.sub)
    sub_idx = idx.get(ev.sub)
    if vc_sub is None or sub_idx is None:
        return
    if ev.kind.startswith("SET"):
        signal_store(signal, ev.flag_id, ev.sub, vc_sub)
        return
    signal_acquire(signal, ev.flag_id, vc_sub)
    update_logic_time(vc_sub, sub_idx)


def _ref_apply_block_ub_vc(
    block_id: int,
    ub_events: List[RwEvent],
    sync_events: List[IntraBlockSyncEvent],
    subs: List[int],
    vt_map: Dict[Tuple[int, int, int], List[int]],
) -> None:
    idx = {sub: pos for pos, sub in enumerate(subs)}
    vc: Dict[int, List[int]] = {sub: [0] * len(subs) for sub in subs}
    signal: Dict[int, Dict[int, List[int]]] = {}
    timeline = _ref_build_block_timeline(block_id, ub_events, sync_events)
    for _tick, tag, ev in timeline:
        if tag == "UB":
            _ref_step_ub_vc(ev, vc, idx, vt_map)
            continue
        if isinstance(ev, IntraBlockSyncEvent):
            _ref_step_sync_vc(ev, vc, idx, signal)


def _ref_build_ub_cross_core_vc(
    ub_events: List[RwEvent], sync_events: List[IntraBlockSyncEvent]
) -> Dict[Tuple[int, int, int], List[int]]:
    """Pre-optimization O(B * N) reference for build_ub_cross_core_vc."""
    vt_map: Dict[Tuple[int, int, int], List[int]] = {}
    by_block: Dict[int, List[Any]] = {}
    for ev in ub_events:
        by_block.setdefault(ev.core, []).append(ev)
    for ev in sync_events:
        by_block.setdefault(ev.core, []).append(ev)

    for block_id, items in by_block.items():
        subs = sorted({_ub_subcore_id(ev) if isinstance(ev, RwEvent) else ev.sub for ev in items})
        if len(subs) < 2:
            continue
        _ref_apply_block_ub_vc(block_id, ub_events, sync_events, subs, vt_map)
    return vt_map


def _brute_force_ub_anchor_hits(
    block_id: int,
    anchor: RwEvent,
    later_evs: List[RwEvent],
    vt_map: Dict[Tuple[int, int, int], List[int]],
    indep: Dict[Tuple[int, int, int], bool],
) -> List[Tuple[Any, ...]]:
    a_sub = _ub_subcore_id(anchor)
    a_iv = Interval(anchor.addr, anchor.addr + anchor.size)
    reported = set()
    hits: List[Tuple[Any, ...]] = []
    for later in later_evs:
        b_sub = _ub_subcore_id(later)
        if b_sub == a_sub or (later.instr_id == anchor.instr_id and later.tick == anchor.tick):
            continue
        if indep.get((block_id, a_sub, b_sub), False):
            continue
        b_iv = Interval(later.addr, later.addr + later.size)
        rule = _ub_cross_core_race_rule(anchor, later) if a_iv.overlap(b_iv) else None
        if rule is None or (b_sub, rule) in reported:
            continue
        if has_happens_before_relation(
            vt_map.get((anchor.core, a_sub, anchor.instr_id)),
            vt_map.get((later.core, b_sub, later.instr_id)),
        ):
            continue
        reported.add((b_sub, rule))
        lo, hi = max(a_iv.lo, b_iv.lo), min(a_iv.hi, b_iv.hi)
        cores = f"{_ub_sub_label(a_sub)},{_ub_sub_label(b_sub)}"
        iids = f"{anchor.instr_id},{later.instr_id}"
        hits.append((rule, block_id, cores, lo, hi - lo, anchor.instr_id, iids, anchor.tick))
    return hits


def _brute_force_ub_block_hits(
    block_id: int,
    block_evs: List[RwEvent],
    vt_map: Dict[Tuple[int, int, int], List[int]],
    indep: Dict[Tuple[int, int, int], bool],
) -> List[Tuple[Any, ...]]:
    evs = sorted(block_evs, key=lambda e: (e.tick, _ub_subcore_id(e), e.line_no))
    if len({_ub_subcore_id(e) for e in evs}) < 2:
        return []
    hits: List[Tuple[Any, ...]] = []
    for i, anchor in enumerate(evs):
        start = i + 1
        hits.extend(_brute_force_ub_anchor_hits(block_id, anchor, evs[start:], vt_map, indep))
    return hits


def _brute_force_ub_cross_core(
    rw_events: List[RwEvent], sync_events: Optional[List[IntraBlockSyncEvent]] = None
) -> List[Tuple[Any, ...]]:
    """O(n^2) pairwise reference for detect_ub_cross_core_races with earliest-later dedup."""
    ub_events = [e for e in rw_events if e.buf_kind == "ub" and not _is_cube_fixpipe_ub_write(e)]
    if not ub_events:
        return []
    vt_map = _ref_build_ub_cross_core_vc(ub_events, sync_events or [])
    indep = _build_veccore_independent_ub_pairs(ub_events)
    by_block: Dict[int, List[RwEvent]] = {}
    for ev in ub_events:
        by_block.setdefault(ev.core, []).append(ev)

    hits: List[Tuple[Any, ...]] = []
    for block_id, block_evs in sorted(by_block.items()):
        hits.extend(_brute_force_ub_block_hits(block_id, block_evs, vt_map, indep))
    return hits


def _brute_force_gm_anchor_hits(
    anchor: GmEvent,
    later_evs: List[GmEvent],
    vt_map: Dict[Tuple[int, int], List[int]],
) -> List[Tuple[Any, ...]]:
    a_iv = Interval(anchor.addr, anchor.addr + anchor.size)
    reported = set()
    hits: List[Tuple[Any, ...]] = []
    for later in later_evs:
        if later.core == anchor.core or (later.instr_id == anchor.instr_id and later.tick == anchor.tick):
            continue
        b_iv = Interval(later.addr, later.addr + later.size)
        rule = _cross_core_race_rule(anchor, later) if a_iv.overlap(b_iv) else None
        if rule is None or rule in reported:
            continue
        if has_happens_before_relation(
            vt_map.get((anchor.core, anchor.instr_id)),
            vt_map.get((later.core, later.instr_id)),
        ):
            continue
        reported.add(rule)
        lo, hi = max(a_iv.lo, b_iv.lo), min(a_iv.hi, b_iv.hi)
        cores = f"{anchor.core},{later.core}" if anchor.core < later.core else f"{later.core},{anchor.core}"
        iids = f"{anchor.instr_id},{later.instr_id}"
        hits.append((rule, anchor.core, cores, lo, hi - lo, anchor.instr_id, iids, anchor.tick))
    return hits


def _brute_force_gm_cross_core_with_sync(
    gm_events: List[GmEvent], sync_events: List[CrossCoreSyncEvent]
) -> List[Tuple[Any, ...]]:
    """O(n^2) pairwise reference for detect_gm_cross_core_races including cross-core sync."""
    if not gm_events:
        return []
    vt_map = build_cross_core_vc(gm_events, sync_events)
    evs = sorted(gm_events, key=lambda e: (e.tick, e.core, e.line_no))
    hits: List[Tuple[Any, ...]] = []
    for i, anchor in enumerate(evs):
        start = i + 1
        hits.extend(_brute_force_gm_anchor_hits(anchor, evs[start:], vt_map))
    return hits


def _canonical_hits(hits: List[Any]) -> List[Tuple[Any, ...]]:
    return [(h.rule, h.core, h.cores, h.addr, h.size, h.instr_id, h.instr_ids, h.tick) for h in hits]


def _make_multi_block_ub_workload(
    num_blocks: int, total_events: int, syncs_per_block: int = 4, seed: int = 20261210
) -> Tuple[List[RwEvent], List[IntraBlockSyncEvent]]:
    rng = random.Random(seed)
    ub_events: List[RwEvent] = []
    sync_events: List[IntraBlockSyncEvent] = []
    per_block = max(1, total_events // num_blocks)
    iid = 1
    for b in range(num_blocks):
        for k in range(per_block):
            sub = rng.choice([0, 1, 2])
            kind = "WRITE" if (k & 1) == 0 else "READ"
            ub_events.append(_make_ub_ev(kind, b, sub, k * 10 + sub, iid, rng.randint(0, 127) * 64, 64, line_no=iid))
            iid += 1
        for s in range(syncs_per_block):
            t = (s + 1) * (per_block * 10 // (syncs_per_block + 1))
            sync_events.append(IntraBlockSyncEvent(kind="SET_INTRA_BLOCK", tick=t, core=b, sub=0, flag_id=s))
            sync_events.append(IntraBlockSyncEvent(kind="WAIT_INTRA_BLOCK", tick=t + 2, core=b, sub=1, flag_id=s))
            sync_events.append(IntraBlockSyncEvent(kind="WAIT_INTRA_BLOCK", tick=t + 3, core=b, sub=2, flag_id=s))
    return ub_events, sync_events


class UbCrossCoreVcParityTests(unittest.TestCase):
    def test_build_ub_cross_core_vc_matches_reference_randomized(self):
        rng = random.Random(20261211)
        ub_events: List[RwEvent] = []
        sync_events: List[IntraBlockSyncEvent] = []
        iid = 1
        for b in range(12):
            allowed_subs = [0] if b == 0 else ([0, 1] if b % 3 == 0 else [0, 1, 2])
            for k in range(40):
                sub = rng.choice(allowed_subs)
                cur_iid = iid - 1 if (k > 0 and k % 9 == 0) else iid
                ub_events.append(_make_ub_ev("WRITE", b, sub, (k // 2) * 10, cur_iid, 0x8000, 64, line_no=iid))
                iid += 1
            if b % 2 == 0:
                sync_events.extend(
                    [
                        IntraBlockSyncEvent(kind="SET_INTRA_BLOCK", tick=50, core=b, sub=0, flag_id=1),
                        IntraBlockSyncEvent(kind="WAIT_INTRA_BLOCK", tick=50, core=b, sub=1, flag_id=1),
                        IntraBlockSyncEvent(kind="SET_INTRA_BLOCKI", tick=120, core=b, sub=1, flag_id=2),
                        IntraBlockSyncEvent(kind="WAIT_INTRA_BLOCKI", tick=130, core=b, sub=2, flag_id=2),
                    ]
                )
        # Sync-only block + block with 1 UB subcore and 1 different sync subcore
        sync_events.append(IntraBlockSyncEvent(kind="SET_INTRA_BLOCK", tick=10, core=99, sub=0, flag_id=0))
        sync_events.append(IntraBlockSyncEvent(kind="WAIT_INTRA_BLOCK", tick=20, core=99, sub=1, flag_id=0))
        ub_events.append(_make_ub_ev("WRITE", 88, 0, 15, iid, 0x1000, 64, line_no=iid))
        sync_events.append(IntraBlockSyncEvent(kind="WAIT_INTRA_BLOCK", tick=25, core=88, sub=1, flag_id=0))

        self.assertEqual(
            build_ub_cross_core_vc(ub_events, sync_events), _ref_build_ub_cross_core_vc(ub_events, sync_events)
        )

    def test_build_ub_cross_core_vc_empty_and_independent_pairs(self):
        syncs = [IntraBlockSyncEvent(kind="SET_INTRA_BLOCK", tick=10, core=0, sub=0, flag_id=1)]
        self.assertEqual(build_ub_cross_core_vc([], syncs), {})
        evs = [
            _make_ub_ev("WRITE", 0, 0, 10, 1, 0x1000),
            _make_ub_ev("WRITE", 0, 1, 20, 2, 0x1000),
            _make_ub_ev("WRITE", 1, 1, 10, 3, 0x1000),
            _make_ub_ev("WRITE", 1, 2, 20, 4, 0x1000),
            _make_ub_ev("WRITE", 2, 0, 10, 5, 0x1000),
            _make_ub_ev("WRITE", 2, 1, 20, 6, 0x1000),
            _make_ub_ev("WRITE", 2, 2, 30, 7, 0x1000),
        ]
        self.assertEqual(
            _build_veccore_independent_ub_pairs(evs),
            {(1, 1, 2): True, (1, 2, 1): True, (2, 1, 2): True, (2, 2, 1): True},
        )


class UbCrossCoreDedupAndParityTests(unittest.TestCase):
    def test_dedup_picks_earliest_tick_later_regardless_of_address_order(self):
        # Earlier cube0 write overlaps two vector0 writes where the later-tick write has a smaller address.
        evs = [
            _make_ub_ev("WRITE", 0, 0, 100, 1, 0x8010, 64, line_no=1),
            _make_ub_ev("WRITE", 0, 1, 120, 3, 0x8000, 64, line_no=3),
            _make_ub_ev("WRITE", 0, 1, 110, 2, 0x8008, 64, line_no=2),
        ]
        hits = detect_ub_cross_core_races(evs, [])
        self.assertEqual([(h.rule, h.instr_ids) for h in hits], [("UB_CROSS_CORE_WAW", "1,2")])

    def test_dedup_preserves_distinct_earlier_events_and_conflicting_subcores(self):
        # Two earlier cube0 writes overlapping one later vector0 write with larger addr -> both reported.
        evs_two_earlier = [
            _make_ub_ev("WRITE", 0, 0, 100, 1, 0x8000, 64, line_no=1),
            _make_ub_ev("WRITE", 0, 0, 110, 2, 0x8000, 64, line_no=2),
            _make_ub_ev("WRITE", 0, 1, 120, 3, 0x8010, 64, line_no=3),
        ]
        self.assertEqual([h.instr_ids for h in detect_ub_cross_core_races(evs_two_earlier, [])], ["1,3", "2,3"])

        # Three-subcore block: cube0 reports earliest vector0 (2) and earliest vector1 (4) once each.
        evs_three_sub = [
            _make_ub_ev("WRITE", 0, 0, 100, 1, 0x8000, 64, line_no=1),
            _make_ub_ev("WRITE", 0, 1, 110, 2, 0x8000, 64, line_no=2),
            _make_ub_ev("WRITE", 0, 1, 115, 3, 0x8000, 64, line_no=3),
            _make_ub_ev("WRITE", 0, 2, 120, 4, 0x8000, 64, line_no=4),
            _make_ub_ev("WRITE", 0, 2, 125, 5, 0x8000, 64, line_no=5),
        ]
        self.assertEqual(
            [(h.cores, h.instr_ids) for h in detect_ub_cross_core_races(evs_three_sub, [])],
            [("cube0,vector0", "1,2"), ("cube0,vector1", "1,4")],
        )

    def test_veccore_only_independent_ub_block_reports_no_races(self):
        evs = [
            _make_ub_ev("WRITE", 0, 1, 100, 1, 0x8000, 64),
            _make_ub_ev("WRITE", 0, 2, 110, 2, 0x8000, 64),
            _make_ub_ev("READ", 0, 1, 120, 3, 0x8000, 64),
        ]
        self.assertEqual(detect_ub_cross_core_races(evs, []), [])

    def test_ub_cross_core_randomized_matches_brute_force(self):
        rng = random.Random(20261212)
        evs: List[RwEvent] = []
        syncs: List[IntraBlockSyncEvent] = []
        iid = 1
        for b in [0, 1, 4, 7]:
            for _ in range(90):
                evs.append(
                    _make_ub_ev(
                        kind=rng.choice(["WRITE", "WRITE", "READ"]),
                        core=b,
                        sub=rng.choice([0, 1, 2]),
                        tick=rng.randint(1, 300),
                        instr_id=iid,
                        addr=rng.randint(0, 0x400),
                        size=rng.choice([0, 32, 64, 128]),
                        buf_kind="l0c" if rng.random() < 0.05 else "ub",
                        instr_name="FIX_L0C_TO_DST" if rng.random() < 0.05 else "TEST_OP",
                        line_no=iid,
                    )
                )
                iid += 1
            evs.append(_make_ub_ev("WRITE", b, 0, 500, 90000 + b, 0x100, 64, line_no=iid))
            evs.append(_make_ub_ev("WRITE", b, 1, 500, 90000 + b, 0x100, 64, line_no=iid + 1))
            iid += 2
            syncs.append(IntraBlockSyncEvent(kind="SET_INTRA_BLOCK", tick=140, core=b, sub=0, flag_id=1))
            syncs.append(IntraBlockSyncEvent(kind="WAIT_INTRA_BLOCK", tick=150, core=b, sub=1, flag_id=1))

        opt_no_sync = _canonical_hits(detect_ub_cross_core_races(evs, []))
        self.assertEqual(opt_no_sync, _brute_force_ub_cross_core(evs, []))
        self.assertTrue(opt_no_sync)

        opt_synced = _canonical_hits(detect_ub_cross_core_races(evs, syncs))
        self.assertEqual(opt_synced, _brute_force_ub_cross_core(evs, syncs))
        self.assertLess(len(opt_synced), len(opt_no_sync))


class GmCrossCoreParityTests(unittest.TestCase):
    def test_gm_cross_core_with_sync_and_single_core_parity(self):
        rng = random.Random(20261213)
        evs = [
            GmEvent(
                kind=rng.choice(["WRITE", "WRITE", "READ"]),
                core=rng.choice([0, 1, 2, 3]),
                tick=rng.randint(1, 500),
                port="mte1",
                instr_id=i + 1,
                addr=rng.randint(0, 0x1000),
                size=rng.choice([0, 32, 64, 128]),
                line_no=i + 1,
            )
            for i in range(300)
        ]
        syncs = [
            CrossCoreSyncEvent(kind="SET_CROSS_CORE", tick=150, core=0, flag_id=1),
            CrossCoreSyncEvent(kind="WAIT_FLAG_DEV", tick=170, core=1, flag_id=1),
            CrossCoreSyncEvent(kind="BAR", tick=300, core=0),
        ]
        opt = _canonical_hits(detect_gm_cross_core_races(evs, syncs))
        self.assertEqual(opt, _brute_force_gm_cross_core_with_sync(evs, syncs))
        self.assertTrue(opt)
        self.assertEqual(detect_gm_cross_core_races([e for e in evs if e.core == 0], []), [])
        self.assertEqual(detect_gm_cross_core_races([e for e in evs if e.core == 0], syncs), [])

    def test_ub_subcore_id_ignores_readonly_setattr_failures(self):
        from npusim.core.report.detections.cross_core_race_detection import (
            _resolve_ub_subcore_id,
            ub_subcore_id,
        )

        class _ReadOnlyEvent:
            def __init__(self):
                object.__setattr__(self, "file", "veccore1_log.txt")
                object.__setattr__(self, "core_type_id", 2)
                object.__setattr__(self, "sub", 0)

            def __setattr__(self, name, value):
                raise AttributeError("%s is read-only: %s" % (type(self).__name__, name))

        class _SlottedEvent:
            __slots__ = ("file", "core_type_id", "sub")

            def __init__(self, file_path: str, core_type_id: int, sub: int):
                self.file = file_path
                self.core_type_id = core_type_id
                self.sub = sub

        _resolve_ub_subcore_id.cache_clear()
        ev = _ReadOnlyEvent()
        self.assertTrue(hasattr(ev, "__dict__"))
        self.assertEqual(ub_subcore_id(ev), 2)
        self.assertEqual(ub_subcore_id(ev), 2)

        slotted = _SlottedEvent("cubecore0_log.txt", 0, 0)
        self.assertFalse(hasattr(slotted, "__dict__"))
        self.assertEqual(ub_subcore_id(slotted), 0)
        self.assertEqual(ub_subcore_id(slotted), 0)
        self.assertGreaterEqual(_resolve_ub_subcore_id.cache_info().hits, 2)

    def test_ub_same_partner_subcore_multi_rule_parity(self):
        evs = [
            _make_ub_ev("WRITE", core=0, sub=0, tick=10, instr_id=1, addr=0x100, size=64),
            _make_ub_ev("WRITE", core=0, sub=1, tick=20, instr_id=2, addr=0x100, size=64),
            _make_ub_ev("READ", core=0, sub=1, tick=30, instr_id=3, addr=0x100, size=64),
            _make_ub_ev("WRITE", core=0, sub=1, tick=40, instr_id=4, addr=0x100, size=64),
        ]
        opt = _canonical_hits(detect_ub_cross_core_races(evs, []))
        ref = _brute_force_ub_cross_core(evs, [])
        self.assertEqual(opt, ref)
        rules_for_first = [(h[0], h[6]) for h in opt if h[5] == 1]
        self.assertEqual(len(rules_for_first), 2)
        self.assertEqual([pair for _, pair in rules_for_first], ["1,2", "1,3"])
        self.assertEqual(len({rule for rule, _ in rules_for_first}), 2)


class UbCrossCoreMultiBlockScalingTests(unittest.TestCase):
    def test_build_ub_cross_core_vc_outperforms_quadratic_reference(self):
        ub_events, sync_events = _make_multi_block_ub_workload(num_blocks=64, total_events=6400, syncs_per_block=4)
        t0 = time.perf_counter()
        ref_vt = _ref_build_ub_cross_core_vc(ub_events, sync_events)
        ref_elapsed = time.perf_counter() - t0

        t1 = time.perf_counter()
        opt_vt = build_ub_cross_core_vc(ub_events, sync_events)
        opt_elapsed = time.perf_counter() - t1

        self.assertEqual(opt_vt, ref_vt)
        self.assertLess(opt_elapsed, ref_elapsed)

    def test_detect_ub_cross_core_races_64_blocks_20k_events(self):
        ub_events, sync_events = _make_multi_block_ub_workload(num_blocks=64, total_events=20000, syncs_per_block=8)
        hits = detect_ub_cross_core_races(ub_events, sync_events)
        self.assertTrue(hits)
        keys = [(h.core, h.tick) for h in hits]
        self.assertEqual(keys, sorted(keys))


if __name__ == "__main__":
    unittest.main()
