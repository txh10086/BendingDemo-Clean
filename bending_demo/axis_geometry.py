"""Physical endpoint representatives and additive bounds for exact-axis connectors.

This module neither patches the planner nor certifies network quality.
It proposes a bounded set of representatives and a relaxed additive bound.
"""
from __future__ import annotations

import heapq
import itertools
import math

from planner import AXES, EPS
from planning_control import check
from search_cost import TubeCost


def heading(direction):
    values = tuple(direction)
    return next((i for i, axis in enumerate(AXES) if tuple(axis) == values), None)


def eligible(p):
    return (p.get("algorithm") == "astar"
            and p.get("routing_style") == "equipment_axes_90deg"
            and not p.get("local_spatial_bends", False)
            and heading(p["start_direction"]) is not None
            and heading(p["end_direction"]) is not None)


def bent_lower_bound(p, cost=None, *, on_expand=None, on_edge=None):
    """At least one bend; relax lengths/obstacles but retain heading/roll costs.

    The ordinary direct-connection check must precede using this bound.
    Negative residual turn weights disable the certificate.
    """
    if not eligible(p):
        return None
    cost = cost or TubeCost(p)
    if any(not math.isfinite(value) or value < 0
           for value in (cost.length, cost.bends, cost.large_c, cost.large_b)):
        return None
    radius, minimum = p["radius_mm"], p["min_straight_mm"]
    ends = p.get("end_straight_mm", [0., 0.])
    # The original manufacturing checker accepts net lengths down to req-EPS.
    a = radius + max(0., max(minimum, ends[0])-EPS)
    b = radius + max(0., max(minimum, ends[1])-EPS)
    sd, ed = heading(p["start_direction"]), heading(p["end_direction"])
    credit = (2-math.pi/2)*radius
    turn_floor = cost.bends
    if cost.cfg:
        turn_floor += .5*cost.large_c*90/cost.cfg["large_c_deg"]
    else:
        turn_floor += .05*90
    if turn_floor-cost.length*credit < 0:
        return None
    delta = [p["end"][k]-p["start"][k]-a*AXES[sd][k]-b*AXES[ed][k]
             for k in range(3)]
    required = sum(1 << (2*k+(value < 0))
                   for k, value in enumerate(delta) if abs(value) > EPS)
    raw_length = a+b+sum(abs(value) for value in delta)
    source = (sd, cost.initial_plane, False, 1 << sd)
    distances, queue = {source: 0.}, [(0., source)]
    expanded = 0
    while queue:
        check()
        value, state = heapq.heappop(queue)
        if value > distances[state]:
            continue
        direction, plane, bent, mask = state
        if on_expand:
            on_expand()
        expanded += 1
        if bent and direction == ed and mask & required == required:
            return dict(value=cost.length*raw_length+value,
                        raw_length_lower_bound_mm=raw_length,
                        terminal_reserves_mm=[a, b], residual_displacement_mm=delta,
                        required_direction_mask=required,
                        minimum_turn_residual=turn_floor-cost.length*credit,
                        automaton_states=expanded,
                        scope="additive exact-axis physical paths with at least one bend",
                        excluded_scope="tolerance-admitted off-axis paths; network-wide quality",
                        manufacturing_length_tolerance_mm=EPS)
        for outgoing in range(6):
            if outgoing//2 == direction//2:
                continue
            if on_edge:
                on_edge()
            next_plane, penalty = cost.turn(direction, outgoing, plane, bent)
            weight = penalty-cost.length*credit
            if weight < 0:
                raise AssertionError("Nonnegative turn-floor precondition is inconsistent")
            following = (outgoing, next_plane, True, mask | (1 << outgoing))
            proposed = value+weight
            if proposed < distances.get(following, math.inf):
                distances[following] = proposed
                heapq.heappush(queue, (proposed, following))
    raise AssertionError("Relaxed heading automaton unexpectedly has no route")


def patterns(sd, ed):
    for bends in (1, 2, 3):
        for middle in itertools.product(range(6), repeat=bends-1):
            directions = (sd, *middle, ed)
            if all(a//2 != b//2 for a, b in zip(directions, directions[1:])):
                yield directions


def representative_lengths(directions, displacement, minimums):
    """Solve each axis independently; propose three splits for a free interval.

    With at most four legs and perpendicular neighbours, an axis occurs at most
    twice. Two same-sign occurrences have a free split; opposite signs have a
    unique minimum-total-length representative. This is not obstacle-complete.
    """
    choices = []
    for axis in range(3):
        indices = [i for i, direction in enumerate(directions) if direction//2 == axis]
        value = displacement[axis]
        if not indices:
            if value != 0:
                return []
            choices.append([{}])
            continue
        if len(indices) == 1:
            i = indices[0]
            length = value*(1 if directions[i] % 2 == 0 else -1)
            if length < minimums[i]-EPS:
                return []
            choices.append([{i: length}])
            continue
        if len(indices) != 2:
            raise AssertionError("More than two legs share an axis")
        i, j = indices
        sign_i = 1 if directions[i] % 2 == 0 else -1
        sign_j = 1 if directions[j] % 2 == 0 else -1
        if sign_i == sign_j:
            total = sign_i*value
            lower, upper = minimums[i], total-minimums[j]
            if upper < lower-EPS:
                return []
            upper = max(lower, upper)
            splits = sorted({lower, upper, (lower+upper)/2})
            choices.append([{i: first, j: total-first} for first in splits])
        else:
            difference = sign_i*value
            first = max(minimums[i], difference+minimums[j])
            choices.append([{i: first, j: first-difference}])
    answers = []
    for assignment in itertools.product(*choices):
        values = {}
        for part in assignment:
            values.update(part)
        answers.append([values[i] for i in range(len(directions))])
    return answers


def proposals(p, cost=None, *, on_expand=None, on_edge=None):
    """Return deterministically ordered physical endpoint representatives."""
    if not eligible(p):
        return []
    cost = cost or TubeCost(p)
    sd, ed = heading(p["start_direction"]), heading(p["end_direction"])
    radius, minimum = p["radius_mm"], p["min_straight_mm"]
    ends = p.get("end_straight_mm", [0., 0.])
    displacement = [b-a for a, b in zip(p["start"], p["end"])]
    result, seen = [], set()
    for directions in patterns(sd, ed):
        check()
        if on_expand:
            on_expand()
        bends = len(directions)-1
        minimums = ([radius+max(minimum, ends[0])]
                    + [2*radius+minimum]*(len(directions)-2)
                    + [radius+max(minimum, ends[1])])
        for lengths in representative_lengths(directions, displacement, minimums):
            check()
            points = [list(p["start"])]
            actual_lengths = []
            for index, (direction, length) in enumerate(zip(directions, lengths)):
                if on_edge:
                    on_edge()
                axis, sign = direction//2, 1 if direction % 2 == 0 else -1
                point = list(points[-1])
                # Close an axis on its final occurrence, changing only that
                # coordinate. Do not force the last 3D point onto the endpoint
                # and accidentally introduce a tiny transverse segment.
                point[axis] = (p["end"][axis] if all(d//2 != axis for d in directions[index+1:])
                               else point[axis]+sign*length)
                actual_lengths.append(sign*(point[axis]-points[-1][axis]))
                points.append(point)
            if points[-1] != list(p["end"]):
                raise AssertionError("Axis equations did not close")
            if any(length < required-EPS for length, required in zip(actual_lengths, minimums)):
                continue
            key = tuple(tuple(point) for point in points)
            if key in seen:
                continue
            seen.add(key)
            plane, bent, penalty = cost.initial_plane, False, 0.
            for a, b in zip(directions, directions[1:]):
                plane, step = cost.turn(a, b, plane, bent)
                penalty += step
                bent = True
            length = sum(actual_lengths)-(2-math.pi/2)*radius*bends
            result.append(dict(vertices=points, directions=list(directions), lengths_mm=actual_lengths,
                               predicted_length_mm=length, predicted_cost=cost.length*length+penalty,
                               bends=bends))
    return sorted(result, key=lambda row: (row["predicted_cost"], row["vertices"]))
