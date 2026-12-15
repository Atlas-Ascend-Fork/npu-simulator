#!/usr/bin/env python3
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

"""Grouped vector-clock and min-heap sweep helpers for GM/UB cross-core race detection."""

import heapq
import os
from dataclasses import dataclass
from functools import lru_cache
from operator import itemgetter
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from npusim.core.report.detections.vector_clock import (
    has_happens_before_relation,
    signal_acquire,
    signal_store,
    update_logic_time,
)

# Cube fixpipe -> UB write instruction set.
# FIX_L0C_TO_DST is issued by cubecore's fixp queue and mirrored by the simulator into
# both veccores of the same core, so it must be excluded from UB cross-subcore races.
CUBE_FIXPIPE_UB_WRITE_NAMES = frozenset({"FIX_L0C_TO_DST"})

_UB_SUB_LABELS: Dict[int, str] = {0: "cube0", 1: "vector0", 2: "vector1"}
_CORE_TYPE_TO_SUB: Dict[int, int] = {1: 0, 2: 1, 3: 2}
_GM_CROSS_CORE_RULES: Dict[Tuple[str, str], str] = {
    ("WRITE", "WRITE"): "GM_CROSS_CORE_WAW",
    ("WRITE", "READ"): "GM_CROSS_CORE_RAW",
    ("READ", "WRITE"): "GM_CROSS_CORE_WAR",
}
_UB_CROSS_CORE_RULES: Dict[Tuple[str, str], str] = {
    ("WRITE", "WRITE"): "UB_CROSS_CORE_WAW",
    ("WRITE", "READ"): "UB_CROSS_CORE_RAW",
    ("READ", "WRITE"): "UB_CROSS_CORE_WAR",
}

_KEY_TICK = itemgetter(0)
_KEY_TICK_TAG = itemgetter(0, 1)
_KEY_ORDER = itemgetter(0, 1, 2)


@dataclass
class _UbBlockSweepState:
    """Mutable sweep state for a single block's UB cross-subcore interval scan."""

    events: List[Any]
    subs: List[int]
    ends: List[int]
    partner_subs: Dict[int, List[int]]
    active_heaps: Dict[int, List[Tuple[int, int]]]
    best_other: Dict[Tuple[int, int, str], int]
    vt_map: Optional[Dict[Tuple[int, int, int], List[int]]]


def ub_sub_label(sub: int) -> str:
    """Subcore label for UB cross-subcore detection: 0->cube0, 1->vector0, 2->vector1."""
    return _UB_SUB_LABELS.get(sub, f"sub{sub}")


def cross_core_race_rule(earlier: Any, later: Any) -> Optional[str]:
    """Decide the GM cross-core race rule from earlier/later kinds; READxREAD returns None."""
    return _GM_CROSS_CORE_RULES.get((earlier.kind, later.kind))


def ub_cross_core_race_rule(earlier: Any, later: Any) -> Optional[str]:
    """Decide the UB cross-subcore race rule from earlier/later kinds; READxREAD returns None."""
    return _UB_CROSS_CORE_RULES.get((earlier.kind, later.kind))


@lru_cache(maxsize=512)
def subcore_id_from_filename(file_path: str) -> Optional[int]:
    """Infer subcore ID from the source filename (cached across repeated log paths)."""
    fname = os.path.basename(file_path)
    if "cubecore" in fname:
        return 0
    if "veccore1" in fname or "vec_core1" in fname:
        return 2
    if "veccore" in fname or "vec_core" in fname:
        return 1
    return None


@lru_cache(maxsize=1024)
def _resolve_ub_subcore_id(file_path: str, core_type_id: Any, sub: int) -> int:
    """Resolve subcore ID from (file, core_type_id, sub) with LRU caching for immutable/slotted events."""
    result = subcore_id_from_filename(file_path)
    if result is None:
        result = _CORE_TYPE_TO_SUB.get(core_type_id, sub)
    return result


def ub_subcore_id(ev: Any) -> int:
    """Infer a unique subcore ID (cubecore->0, veccore0->1, veccore1->2) with LRU and per-event caching."""
    cached = getattr(ev, "_ub_subcore_id", None)
    if cached is not None:
        return cached
    result = _resolve_ub_subcore_id(ev.file, ev.core_type_id, ev.sub)
    if hasattr(ev, "__dict__"):
        try:
            setattr(ev, "_ub_subcore_id", result)
        except (AttributeError, TypeError):
            pass
    return result


def is_cube_fixpipe_ub_write(ev: Any) -> bool:
    """Return True when ev is a cubecore fixpipe UB write mirrored into veccores."""
    return ev.kind == "WRITE" and ev.instr_name in CUBE_FIXPIPE_UB_WRITE_NAMES


def build_veccore_independent_ub_pairs(ub_events: List[Any]) -> Dict[Tuple[int, int, int], bool]:
    """Identify same-core (veccore0, veccore1) subcore pairs that own independent UBs."""
    vec_subs_by_core: Dict[int, Set[int]] = {}
    for ev in ub_events:
        sub = ub_subcore_id(ev)
        if sub in (1, 2):
            vec_subs_by_core.setdefault(ev.core, set()).add(sub)

    pairs: Dict[Tuple[int, int, int], bool] = {}
    for core_id, subs in sorted(vec_subs_by_core.items()):
        if len(subs) >= 2:
            pairs[(core_id, 1, 2)] = True
            pairs[(core_id, 2, 1)] = True
    return pairs


def is_independent_ub_pair(core: int, sub_a: int, sub_b: int, pairs: Dict[Tuple[int, int, int], bool]) -> bool:
    """Check whether (core, sub_a, sub_b) are two veccore subcores with independent UBs."""
    return pairs.get((core, sub_a, sub_b), False)


def _is_mirror_or_disjoint(cur_ev: Any, other_ev: Any, cur_lo: int, cur_hi: int) -> bool:
    """Return True when two accesses are a same-tick mirror or have disjoint/empty ranges."""
    if other_ev.instr_id == cur_ev.instr_id and other_ev.tick == cur_ev.tick:
        return True
    other_lo = other_ev.addr
    other_hi = other_lo + other_ev.size
    return cur_hi <= other_lo or other_hi <= cur_lo


def _is_gm_sync_cleared(
    earlier: Any,
    later: Any,
    vt_map: Optional[Dict[Tuple[int, int], List[int]]],
) -> bool:
    """Return True when the cross-core GM vector clock establishes happens-before."""
    if vt_map is None:
        return False
    earlier_vt = vt_map.get((earlier.core, earlier.instr_id))
    later_vt = vt_map.get((later.core, later.instr_id))
    return has_happens_before_relation(earlier_vt, later_vt)


def record_cross_core_pair(
    events: List[Any],
    i: int,
    j: int,
    cur_ev: Any,
    cur_lo: int,
    cur_hi: int,
    best_other: Dict[Tuple[int, str], int],
    vt_map: Optional[Dict[Tuple[int, int], List[int]]],
) -> None:
    """Record overlap pair (i, j) in best_other when cross-core, non-mirror, and unsynchronized."""
    other_ev = events[j]
    if other_ev.core == cur_ev.core or _is_mirror_or_disjoint(cur_ev, other_ev, cur_lo, cur_hi):
        return
    if i < j:
        rep_idx, other_idx = i, j
        earlier, later = cur_ev, other_ev
    else:
        rep_idx, other_idx = j, i
        earlier, later = other_ev, cur_ev
    rule = cross_core_race_rule(earlier, later)
    if rule is None:
        return
    key = (rep_idx, rule)
    prev_best = best_other.get(key)
    if prev_best is not None and other_idx >= prev_best:
        return
    if _is_gm_sync_cleared(earlier, later, vt_map):
        return
    best_other[key] = other_idx


def _sweep_gm_cross_core_pairs(
    events: List[Any],
    vt_map: Optional[Dict[Tuple[int, int], List[int]]],
) -> Dict[Tuple[int, str], int]:
    """Sweep GM events in address order with a min-heap of active intervals."""
    ends = [ev.addr + ev.size for ev in events]
    addr_order = sorted(range(len(events)), key=lambda idx: (events[idx].addr, ends[idx], idx))
    active_heap: List[Tuple[int, int]] = []
    best_other: Dict[Tuple[int, str], int] = {}
    for i in addr_order:
        cur_ev = events[i]
        cur_lo = cur_ev.addr
        cur_hi = ends[i]
        while active_heap and active_heap[0][0] <= cur_lo:
            heapq.heappop(active_heap)
        for _, j in active_heap:
            record_cross_core_pair(events, i, j, cur_ev, cur_lo, cur_hi, best_other, vt_map)
        if cur_hi > cur_lo:
            heapq.heappush(active_heap, (cur_hi, i))
    return best_other


def _collect_gm_cross_core_hits(
    events: List[Any],
    best_other: Dict[Tuple[int, str], int],
    make_violation: Callable[[Any, Any, str], Any],
) -> List[Any]:
    """Materialize GM cross-core violations in deterministic rep-then-later tick order."""
    by_rep: Dict[int, List[Tuple[int, str]]] = {}
    for (rep_idx, rule), other_idx in best_other.items():
        by_rep.setdefault(rep_idx, []).append((other_idx, rule))
    hits: List[Any] = []
    for rep_idx, entries in sorted(by_rep.items()):
        earlier = events[rep_idx]
        for other_idx, rule in sorted(entries):
            hits.append(make_violation(earlier, events[other_idx], rule))
    return hits


def run_gm_cross_core_detection(
    gm_events: List[Any],
    sync_events: Optional[List[Any]],
    build_vc_fn: Callable[[List[Any], List[Any]], Dict[Tuple[int, int], List[int]]],
    make_violation: Callable[[Any, Any, str], Any],
) -> List[Any]:
    """Run GM cross-core race detection using min-heap active-interval sweep."""
    if not gm_events:
        return []
    # Cross-core GM races require two distinct cores (earlier.core != later.core),
    # so single-core GM traffic cannot produce a race even when cross-core syncs exist;
    # intentionally skip build_vc_fn (which is pure/side-effect-free) on this fast path.
    first_core = gm_events[0].core
    if all(ev.core == first_core for ev in gm_events):
        return []
    sync_list = sync_events or []
    has_cross_core_sync = any(ev.kind in ("SET_CROSS_CORE", "WAIT_FLAG_DEV", "WAIT_FLAG_DEVI") for ev in sync_list)
    vt_map = build_vc_fn(gm_events, sync_list) if has_cross_core_sync else None
    events = sorted(gm_events, key=lambda ev: (ev.tick, ev.core, ev.line_no))
    best_other = _sweep_gm_cross_core_pairs(events, vt_map)
    return _collect_gm_cross_core_hits(events, best_other, make_violation)


def _is_intra_block_sync(ev: Any, sync_event_cls: Optional[type]) -> bool:
    """Return True when ev is an intra-block sync event."""
    if sync_event_cls is not None:
        return isinstance(ev, sync_event_cls)
    return hasattr(ev, "flag_id") and hasattr(ev, "kind")


def _group_sync_by_block(
    sync_events: List[Any],
    ub_by_block: Dict[int, List[Tuple[int, int, int, Any]]],
) -> Tuple[Dict[int, List[Any]], Dict[int, Set[int]]]:
    """Group intra-block sync events by block for blocks that have UB events."""
    sync_by_block: Dict[int, List[Any]] = {}
    sync_subs_by_block: Dict[int, Set[int]] = {}
    for ev in sync_events:
        block_id = ev.core
        if block_id in ub_by_block:
            sync_by_block.setdefault(block_id, []).append(ev)
            sync_subs_by_block.setdefault(block_id, set()).add(ev.sub)
    return sync_by_block, sync_subs_by_block


def _apply_ub_block_vc_unsynced(
    block_id: int,
    block_ub: List[Tuple[int, int, int, Any]],
    subs: List[int],
    vt_map: Dict[Tuple[int, int, int], List[int]],
) -> None:
    """Advance per-subcore logical clocks for a block without intra-block sync events."""
    idx = {sub: pos for pos, sub in enumerate(subs)}
    vc = [[0] * len(subs) for _ in subs]
    for _tick, sub, _, ev in sorted(block_ub, key=_KEY_TICK):
        sub_idx = idx.get(sub)
        if sub_idx is None:
            continue
        vc_sub = vc[sub_idx]
        update_logic_time(vc_sub, sub_idx)
        vt_map[(block_id, sub, ev.instr_id)] = list(vc_sub)


def _step_ub_block_vc_sync(
    ev: Any,
    sub: int,
    sub_idx: int,
    vc_sub: List[int],
    signal: Dict[int, Dict[int, List[int]]],
) -> None:
    """Apply a single SET_INTRA_BLOCK or WAIT_INTRA_BLOCK event to a block vector clock."""
    if ev.kind.startswith("SET"):
        signal_store(signal, ev.flag_id, sub, vc_sub)
        return
    signal_acquire(signal, ev.flag_id, vc_sub)
    update_logic_time(vc_sub, sub_idx)


def _apply_ub_block_vc_synced(
    block_id: int,
    block_ub: List[Tuple[int, int, int, Any]],
    block_sync: List[Any],
    subs: List[int],
    vt_map: Dict[Tuple[int, int, int], List[int]],
    sync_event_cls: Optional[type],
) -> None:
    """Build per-subcore vector clocks for a block with intra-block sync events."""
    idx = {sub: pos for pos, sub in enumerate(subs)}
    vc = [[0] * len(subs) for _ in subs]
    signal: Dict[int, Dict[int, List[int]]] = {}
    timeline: List[Tuple[int, int, int, Any]] = [(tick, 0, sub, ev) for tick, sub, _, ev in block_ub]
    for ev in block_sync:
        timeline.append((ev.tick, 1, ev.sub, ev))
    timeline.sort(key=_KEY_TICK_TAG)
    for _tick, tag, sub, ev in timeline:
        sub_idx = idx.get(sub)
        if sub_idx is None:
            continue
        vc_sub = vc[sub_idx]
        if tag == 0:
            update_logic_time(vc_sub, sub_idx)
            vt_map[(block_id, sub, ev.instr_id)] = list(vc_sub)
            continue
        if _is_intra_block_sync(ev, sync_event_cls):
            _step_ub_block_vc_sync(ev, sub, sub_idx, vc_sub, signal)


def build_ub_cross_core_vc_grouped(
    ub_by_block: Dict[int, List[Tuple[int, int, int, Any]]],
    subs_by_block: Dict[int, Set[int]],
    sync_events: List[Any],
    only_synced_blocks: bool = False,
    sync_event_cls: Optional[type] = None,
) -> Dict[Tuple[int, int, int], List[int]]:
    """Build UB cross-subcore vector clocks from events already grouped per block."""
    vt_map: Dict[Tuple[int, int, int], List[int]] = {}
    if not ub_by_block:
        return vt_map
    sync_by_block, sync_subs_by_block = _group_sync_by_block(sync_events, ub_by_block)
    blocks_iter = sync_by_block.keys() if only_synced_blocks else ub_by_block.keys()
    for block_id in blocks_iter:
        block_ub = ub_by_block.get(block_id)
        if not block_ub:
            continue
        block_sync = sync_by_block.get(block_id)
        subs_set = set(subs_by_block.get(block_id, ()))
        if block_sync:
            subs_set |= sync_subs_by_block.get(block_id, set())
        if len(subs_set) < 2:
            continue
        subs = sorted(subs_set)
        if block_sync:
            _apply_ub_block_vc_synced(block_id, block_ub, block_sync, subs, vt_map, sync_event_cls)
        else:
            _apply_ub_block_vc_unsynced(block_id, block_ub, subs, vt_map)
    return vt_map


def group_ub_events_by_block(
    events: List[Any], filter_ub: bool = False
) -> Tuple[Dict[int, List[Tuple[int, int, int, Any]]], Dict[int, Set[int]]]:
    """Group UB events and their observed subcore IDs per block in a single O(N) pass."""
    ub_by_block: Dict[int, List[Tuple[int, int, int, Any]]] = {}
    subs_by_block: Dict[int, Set[int]] = {}
    for ev in events:
        if filter_ub and (ev.buf_kind != "ub" or is_cube_fixpipe_ub_write(ev)):
            continue
        block_id = ev.core
        sub = ub_subcore_id(ev)
        ub_by_block.setdefault(block_id, []).append((ev.tick, sub, ev.line_no, ev))
        subs_by_block.setdefault(block_id, set()).add(sub)
    return ub_by_block, subs_by_block


def build_ub_cross_core_vc_events(
    ub_events: List[Any],
    sync_events: List[Any],
    sync_event_cls: Optional[type] = None,
) -> Dict[Tuple[int, int, int], List[int]]:
    """Pre-group UB events per block and build UB cross-subcore vector clocks."""
    if not ub_events:
        return {}
    ub_by_block, subs_by_block = group_ub_events_by_block(ub_events, filter_ub=False)
    return build_ub_cross_core_vc_grouped(
        ub_by_block,
        subs_by_block,
        sync_events,
        only_synced_blocks=False,
        sync_event_cls=sync_event_cls,
    )


def _partners_for_sub(sub: int, block_sub_list: List[int], has_independent_vecs: bool) -> List[int]:
    """Return conflicting partner subcores for sub within one block."""
    excluded = {sub, 1, 2} if (has_independent_vecs and sub in (1, 2)) else {sub}
    return [other for other in block_sub_list if other not in excluded]


def _build_block_partner_subs(block_subs_set: Set[int]) -> Dict[int, List[int]]:
    """Build valid conflicting partner lists per subcore, skipping independent veccore UBs."""
    if len(block_subs_set) < 2:
        return {}
    has_independent_vecs = 1 in block_subs_set and 2 in block_subs_set
    block_sub_list = sorted(block_subs_set)
    return {sub: _partners_for_sub(sub, block_sub_list, has_independent_vecs) for sub in block_sub_list}


def _select_active_ub_blocks(subs_by_block: Dict[int, Set[int]]) -> List[Tuple[int, Dict[int, List[int]]]]:
    """Select blocks that have at least one valid conflicting subcore pair."""
    active_blocks: List[Tuple[int, Dict[int, List[int]]]] = []
    for block_id, block_subs_set in sorted(subs_by_block.items()):
        partner_subs = _build_block_partner_subs(block_subs_set)
        if any(partner_subs.values()):
            active_blocks.append((block_id, partner_subs))
    return active_blocks


def _is_ub_sync_cleared(
    earlier: Any,
    earlier_sub: int,
    later: Any,
    later_sub: int,
    vt_map: Optional[Dict[Tuple[int, int, int], List[int]]],
) -> bool:
    """Return True when the intra-block UB vector clock establishes happens-before."""
    if vt_map is None:
        return False
    earlier_vt = vt_map.get((earlier.core, earlier_sub, earlier.instr_id))
    later_vt = vt_map.get((later.core, later_sub, later.instr_id))
    return has_happens_before_relation(earlier_vt, later_vt)


def record_ub_cross_core_pair(
    block_events: List[Any],
    i: int,
    j: int,
    cur_ev: Any,
    cur_sub: int,
    cur_lo: int,
    cur_hi: int,
    other_sub: int,
    best_other: Dict[Tuple[int, int, str], int],
    vt_map: Optional[Dict[Tuple[int, int, int], List[int]]],
) -> None:
    """Record an overlapping cross-subcore UB pair (i, j) in best_other."""
    other_ev = block_events[j]
    if _is_mirror_or_disjoint(cur_ev, other_ev, cur_lo, cur_hi):
        return
    if i < j:
        rep_idx, other_idx = i, j
        earlier, later = cur_ev, other_ev
        earlier_sub, later_sub = cur_sub, other_sub
    else:
        rep_idx, other_idx = j, i
        earlier, later = other_ev, cur_ev
        earlier_sub, later_sub = other_sub, cur_sub
    rule = ub_cross_core_race_rule(earlier, later)
    if rule is None:
        return
    # Deliberately deduplicate UB by (rep_idx, later_sub, rule) rather than GM's (rep_idx, rule)
    # so one earlier event reports its earliest conflict per distinct partner subcore and per rule
    # (e.g., cube0 vs both vector0 and vector1, or WAW + RAW against the same partner subcore).
    key = (rep_idx, later_sub, rule)
    prev_best = best_other.get(key)
    if prev_best is not None and other_idx >= prev_best:
        return
    if _is_ub_sync_cleared(earlier, earlier_sub, later, later_sub, vt_map):
        return
    best_other[key] = other_idx


def _sweep_ub_partner_heap(
    state: _UbBlockSweepState,
    i: int,
    cur_ev: Any,
    cur_sub: int,
    other_sub: int,
) -> None:
    """Evict expired intervals from other_sub's active heap and record overlapping UB pairs."""
    heap = state.active_heaps.get(other_sub)
    if heap is None:
        return
    cur_lo = cur_ev.addr
    cur_hi = state.ends[i]
    while heap and heap[0][0] <= cur_lo:
        heapq.heappop(heap)
    for _, j in heap:
        record_ub_cross_core_pair(
            state.events,
            i,
            j,
            cur_ev,
            cur_sub,
            cur_lo,
            cur_hi,
            other_sub,
            state.best_other,
            state.vt_map,
        )


def _sweep_ub_block_pairs(
    block_events: List[Any],
    block_subs: List[int],
    partner_subs: Dict[int, List[int]],
    vt_map: Optional[Dict[Tuple[int, int, int], List[int]]],
) -> Dict[Tuple[int, int, str], int]:
    """Sweep one block's UB events in address order with per-subcore min-heaps."""
    ends = [ev.addr + ev.size for ev in block_events]
    addr_order = sorted(range(len(block_events)), key=lambda idx: (block_events[idx].addr, ends[idx], idx))
    state = _UbBlockSweepState(
        events=block_events,
        subs=block_subs,
        ends=ends,
        partner_subs=partner_subs,
        active_heaps={sub: [] for sub in partner_subs},
        best_other={},
        vt_map=vt_map,
    )
    for i in addr_order:
        cur_ev = block_events[i]
        cur_sub = block_subs[i]
        partners = partner_subs.get(cur_sub, ())
        for other_sub in partners:
            _sweep_ub_partner_heap(state, i, cur_ev, cur_sub, other_sub)
        cur_heap = state.active_heaps.get(cur_sub)
        if partners and cur_heap is not None and ends[i] > cur_ev.addr:
            heapq.heappush(cur_heap, (ends[i], i))
    return state.best_other


def _collect_ub_block_hits(
    block_id: int,
    block_events: List[Any],
    block_subs: List[int],
    best_other: Dict[Tuple[int, int, str], int],
    make_violation: Callable[[int, Any, int, Any, int, str], Any],
) -> List[Any]:
    """Materialize UB cross-subcore violations in deterministic rep-then-later tick order."""
    by_rep: Dict[int, List[Tuple[int, str, int]]] = {}
    for (rep_idx, later_sub, rule), other_idx in best_other.items():
        by_rep.setdefault(rep_idx, []).append((other_idx, rule, later_sub))
    hits: List[Any] = []
    for rep_idx, entries in sorted(by_rep.items()):
        earlier = block_events[rep_idx]
        earlier_sub = block_subs[rep_idx]
        for other_idx, rule, later_sub in sorted(entries):
            later = block_events[other_idx]
            hits.append(make_violation(block_id, earlier, earlier_sub, later, later_sub, rule))
    return hits


def run_ub_cross_core_detection(
    rw_events: List[Any],
    sync_events: Optional[List[Any]],
    sync_event_cls: Optional[type],
    make_violation: Callable[[int, Any, int, Any, int, str], Any],
) -> List[Any]:
    """Run UB cross-subcore race detection across all active blocks."""
    ub_by_block, subs_by_block = group_ub_events_by_block(rw_events, filter_ub=True)
    if not ub_by_block:
        return []
    active_blocks = _select_active_ub_blocks(subs_by_block)
    if not active_blocks:
        return []
    sync_list = sync_events or []
    has_intra_wait = any(_is_intra_block_sync(ev, sync_event_cls) and not ev.kind.startswith("SET") for ev in sync_list)
    vt_map = (
        build_ub_cross_core_vc_grouped(
            ub_by_block,
            subs_by_block,
            sync_list,
            only_synced_blocks=True,
            sync_event_cls=sync_event_cls,
        )
        if has_intra_wait
        else None
    )
    hits: List[Any] = []
    for block_id, partner_subs in active_blocks:
        ordered = sorted(ub_by_block.get(block_id, ()), key=_KEY_ORDER)
        block_events = [item[3] for item in ordered]
        block_subs = [item[1] for item in ordered]
        best_other = _sweep_ub_block_pairs(block_events, block_subs, partner_subs, vt_map)
        hits.extend(_collect_ub_block_hits(block_id, block_events, block_subs, best_other, make_violation))
    return hits
