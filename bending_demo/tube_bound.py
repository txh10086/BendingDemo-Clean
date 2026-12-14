"""Manufacturing-reserve lower bound and its equal-value arithmetic path.

Constants belong to one immutable graph. Missing direction-mask entries use
the reference implementation, which fills the same per-cost bend table.
"""
import math
from collections import deque
from planner import AXES, EPS
from search_cost import paid_position, paid_straight
from planning_control import count

def base_bound(graph, state):
    if state == graph.target: return 0.
    ix, direction, run, plane, bent = state
    paid = paid_position(graph.position(ix), AXES[direction], run, graph.radius, bent)
    return graph.cost.lower_bound(paid, direction, graph.ed)

def manufacturing_bound(self, state):
    original = base_bound(self, state)
    if state == self.target:
        return original
    ix, direction, run, plane, bent = state
    cost, radius, p = self.cost, self.radius, self.p
    penalty = cost.bends + (
        .5 * cost.large_c * 90. / cost.cfg["large_c_deg"] if cost.cfg else .05 * 90.
    )
    residual = penalty - cost.length * (2 - math.pi / 2) * radius
    if residual < 0:
        return original
    point = self.position(ix)
    end = p["end"]
    first_minimum = self.run_min if bent else max(
        self.run_min, radius + p.get("end_straight_mm", [0, 0])[0])
    start_reserve = max(0., first_minimum - run)
    end_reserve = radius + max(
        p["min_straight_mm"], p.get("end_straight_mm", [0, 0])[1])
    unpaid = run - (radius if bent else 0) - paid_straight(run, radius, bent)
    delta = [
        end[k] - end_reserve * AXES[self.ed][k]
        - point[k] - start_reserve * AXES[direction][k]
        for k in range(3)
    ]
    required = sum(1 << (2 * k + (v < 0))
                   for k, v in enumerate(delta) if abs(v) > 1e-7)
    key = (direction, self.ed, required)
    if key not in cost._bend_bounds:
        # Use the mask directly: rebuilding a synthetic point and subtracting
        # it again can cross the direction-mask tolerance through cancellation.
        queue = deque([(direction, 1 << direction, 0)])
        seen = {(direction, 1 << direction)}
        while queue:
            heading, mask, turns = queue.popleft()
            if heading == self.ed and mask & required == required:
                cost._bend_bounds[key] = turns
                break
            for nxt in range(6):
                if heading // 2 == nxt // 2:
                    continue
                item = (nxt, mask | (1 << nxt))
                if item not in seen:
                    seen.add(item)
                    queue.append((*item, turns + 1))
    turns = max(cost._bend_bounds[key], 2 if direction == self.ed else 1)
    with_turn = cost.length * (
        unpaid + start_reserve + end_reserve + sum(abs(v) for v in delta)
    ) + residual * turns
    without_turn = math.inf
    if direction == self.ed:
        raw = [end[k] - point[k] for k in range(3)]
        distance = sum(raw[k] * AXES[direction][k] for k in range(3))
        if (distance >= -EPS
                and all(abs(raw[k] - distance * AXES[direction][k]) <= EPS for k in range(3))
                and run + distance >= end_reserve - EPS):
            without_turn = cost.length * (distance + unpaid)
    bound = min(with_turn, without_turn)
    # State run values are rounded to 9 decimals by the unchanged graph.
    bound -= 1e-7 * (1 + abs(bound))
    return max(original, bound)


def constants(graph):
    values = getattr(graph, "_bound_constants", None)
    if values is None:
        p, cost, radius = graph.p, graph.cost, graph.radius
        penalty = cost.bends + (
            .5 * cost.large_c * 90. / cost.cfg["large_c_deg"] if cost.cfg else .05 * 90.)
        residual = penalty - cost.length * (2 - math.pi / 2) * radius
        ends = p.get("end_straight_mm", [0, 0])
        end_reserve = radius + max(p["min_straight_mm"], ends[1])
        end = tuple(p["end"])
        shifted_end = tuple(end[k] - end_reserve * AXES[graph.ed][k] for k in range(3))
        values = (radius, cost.length, penalty, residual, end, shifted_end,
                  max(graph.run_min, radius + ends[0]), graph.run_min, end_reserve)
        graph._bound_constants = values
        count("bound_arithmetic_contexts")
    return values


def mask(x, y, z):
    # The original sum adds distinct integer bits, so OR is exactly equivalent.
    return (((2 if x < 0 else 1) if abs(x) > 1e-7 else 0)
            | ((8 if y < 0 else 4) if abs(y) > 1e-7 else 0)
            | ((32 if z < 0 else 16) if abs(z) > 1e-7 else 0))


def fallback(graph, state):
    count("bound_arithmetic_fallbacks")
    return manufacturing_bound(graph, state)


def fast_bound(self, state):
    count("bound_arithmetic_calls")
    if state == self.target:
        return 0.
    ix, direction, run, plane, bent = state
    radius, length, penalty, residual, end, shifted, first, later, end_reserve = constants(self)
    px, py, pz = self.position(ix)
    ax, ay, az = AXES[direction]
    ex, ey, ez = end
    offset = max(-radius, radius-run) if bent else -min(radius, run)
    # Same paid_position multiplication/addition and lower_bound subtraction.
    dx, dy, dz = ex-(px+ax*offset), ey-(py+ay*offset), ez-(pz+az*offset)
    table = self.cost._bend_bounds
    turns = table.get((direction, self.ed, mask(dx, dy, dz)))
    if turns is None:
        return fallback(self, state)
    # Retain CPython sum and its original term order. The distance's opposite
    # subtraction sign disappears in each exact float multiplication.
    original = length * math.sqrt(sum((dx*dx, dy*dy, dz*dz))) + penalty * turns
    if residual < 0:
        return original
    original = max(original, length*sum((abs(dx), abs(dy), abs(dz))) + residual*turns)

    start_reserve = max(0., (later if bent else first)-run)
    unpaid = run-(radius if bent else 0)-max(0., run-radius*(1+bent))
    # shifted_end hoists only the first subtraction, preserving left-to-right
    # order of end - end_reserve*end_axis - point - start_reserve*start_axis.
    dx, dy, dz = (shifted[0]-px-start_reserve*ax,
                  shifted[1]-py-start_reserve*ay,
                  shifted[2]-pz-start_reserve*az)
    turns = table.get((direction, self.ed, mask(dx, dy, dz)))
    if turns is None:
        return fallback(self, state)
    turns = max(turns, 2 if direction == self.ed else 1)
    with_turn = length * (unpaid+start_reserve+end_reserve+sum((abs(dx), abs(dy), abs(dz)))) + residual*turns
    without_turn = math.inf
    if direction == self.ed:
        rx, ry, rz = ex-px, ey-py, ez-pz
        distance = sum((rx*ax, ry*ay, rz*az))
        if (distance >= -EPS
                and abs(rx-distance*ax) <= EPS
                and abs(ry-distance*ay) <= EPS
                and abs(rz-distance*az) <= EPS
                and run+distance >= end_reserve-EPS):
            without_turn = length*(distance+unpaid)
    bound = min(with_turn, without_turn)
    bound -= 1e-7*(1+abs(bound))
    return max(original, bound)

