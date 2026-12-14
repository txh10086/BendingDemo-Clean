"""Bounded strict-axis precheck within the existing route_edge entry.

Every returned representative passes the shared finished-geometry validator.
The fallback owns the original direct/reuse/search policy; budgets are deducted.
"""
import time
import axis_geometry as geometry
import network_planner as network
from collision import capsule, prepared
from evaluation import tube_metrics
from planner import EPS, GeometryError, add, dist, dot, mul, sub, unit
from planning_control import (SearchStopped, SearchWorkExhausted, charge_search_work,
    check, count, remaining, scope, search_work_scope, timed)
from route_candidates import diverse
from search_cost import TubeCost

TOLERANCE = 1e-9
MAX_PRECHECK_S = .12
PRECHECK_SHARE = .25
MAX_RETURNED = 3


class IterationExhausted(Exception):
    pass


def failure(edge, receipt, reason):
    receipt["termination"] = reason
    return [], dict(code="NO_VALID_PIPE", connection=edge,
                    axis_connector=receipt,
                    time_budget_exhausted=reason in ("time_limit", "remaining_time_below_minimum"))


def port_reservations(edge, p, fittings):
    """The same other-port escape reservations as the original search entry."""
    escape = p["network_options"].get("port_escape_mm", 0)
    mounted = {f["mount"]["device_port"]: f["ports"][1] for f in fittings if f.get("mount")}
    outlets = [mounted.get(port["id"], port) for port in p["ports"]]
    return [capsule(port["seat"], add(port["seat"], mul(
        port["axis"], max(escape, port["min_straight_mm"]))),
        p["diameter_mm"]/2, "reserved-port/"+port["id"])
        for port in outlets if escape and port["id"] not in edge]


def certified(full, receipt, candidates, iteration_limit):
    """Append only finished, independently checked candidates; partials never escape."""
    def expansion():
        check()
        if receipt["iterations_used"] >= iteration_limit:
            raise IterationExhausted
        receipt["iterations_used"] += 1

    def edge():
        check()
        charge_search_work()
        receipt["generated_edges"] += 1

    cost = TubeCost(full)
    bound = geometry.bent_lower_bound(full, cost, on_expand=expansion, on_edge=edge)
    receipt["bound"] = bound
    if bound is None:
        receipt["termination"] = "unsupported_bound"
        return
    options = geometry.proposals(full, cost, on_expand=expansion, on_edge=edge)
    receipt["proposals"] = len(options)
    for proposal in options:
        check()
        gap = proposal["predicted_cost"]-bound["value"]
        if gap < -TOLERANCE:
            raise AssertionError("Proposed exact-axis cost is below its relaxed bound")
        if gap > TOLERANCE:
            continue
        receipt["validation_calls"] += 1
        try:
            candidate = network.fillet(proposal["vertices"], full)
        except GeometryError as error:
            rejects = receipt["rejections"]
            rejects[error.code] = rejects.get(error.code, 0)+1
            continue
        actual = cost.candidate_cost(candidate)
        if abs(actual-proposal["predicted_cost"]) > TOLERANCE:
            raise AssertionError("Independent finished cost disagrees with prediction")
        if abs(actual-bound["value"]) > TOLERANCE:
            continue
        candidate["execution"] = dict(
            requested_algorithm=full["algorithm"],
            actual_algorithm="analytic_axis_connector",
            source=dict(source="local physical endpoint representative and additive bound",
                        version="axis-connector/1.0"),
            axis_certificate=dict(
                bound=bound, actual_additive_cost=actual,
                predicted_additive_cost=proposal["predicted_cost"],
                absolute_cost_tolerance=TOLERANCE,
                exact_axis_vertices=True,
                scope="current physical endpoints; additive exact-axis paths with at least one bend",
                excludes=["tolerance-admitted off-axis paths", "network-wide quality"],
                cost=cost.describe(),
            ),
        )
        candidate["metrics"] = tube_metrics(candidate, full, full["evaluation"], clearance=False)
        candidate["geometry_context"] = {
            k: full[k] for k in
            ("start", "end", "start_direction", "end_direction", "end_straight_mm")
        }
        candidate["contacts"] = full["_contacts"]
        check()
        candidates.append(candidate)
    receipt["termination"] = "representatives_exhausted"


@timed("axis_connector_route_edge")
def route_edge(edge, p, fittings, occupied, cache, seed_offset, reuse=(), *, fallback):
    if (p["algorithm"] == "astar"
            and p.get("routing_style") == "equipment_axes_90deg"
            and p.get("local_spatial_bends", False)):
        from local_connector import route_edge as local_route
        return local_route(edge,p,fittings,occupied,cache,seed_offset,reuse,fallback=fallback)
    if (p["algorithm"] != "astar"
            or p.get("routing_style") != "equipment_axes_90deg"
            or p.get("local_spatial_bends", False)):
        return fallback(edge, p, fittings, occupied, cache, seed_offset, reuse)
    available = remaining(p["planner_options"]["time_limit_s"])
    deadline = time.monotonic()+available
    receipt = dict(version="axis-connector/1.0", allocated_s=min(MAX_PRECHECK_S, PRECHECK_SHARE*available),
                   iterations_used=0, generated_edges=0, search_work_used=0,
                   proposals=0, validation_calls=0, rejections={}, fallback=False,
                   original_options=dict(p["planner_options"]),
                   fallback_budget_policy="deduct precheck usage from each original graph invocation; "
                                          "preserve original conditional history retry; not a new global edge quota",
                   budget_units="one automaton state or direction pattern per iteration; "
                                "one generated automaton edge/representative leg or collision segment query per work unit")
    started = time.monotonic()
    try:
        with scope(deadline=deadline):
            em = network.endpoint_map(p, fittings)
            a, b = map(em.get, edge)
            coincident = dist(a["seat"], b["seat"]) < EPS
            direct = (not coincident
                      and dot(unit(sub(b["seat"], a["seat"])), a["axis"]) > .999999
                      and dot(a["axis"], b["axis"]) < -.999999)
            matching_reuse = any(
                tuple(sorted(tube["connection"])) == tuple(sorted(edge))
                and dist((tube["vertices"] if tube["connection"] == edge
                          else list(reversed(tube["vertices"])))[0], a["seat"]) <= 1e-6
                and dist((tube["vertices"] if tube["connection"] == edge
                          else list(reversed(tube["vertices"])))[-1], b["seat"]) <= 1e-6
                for tube in reuse
            )
            # Keep the complete old reuse/direct policy, including invalid reuse
            # falling through to its own search. Never substitute a zero-bend proof.
            if coincident or direct or matching_reuse:
                count("axis_connector_bypass_existing_policy")
                return fallback(edge, p, fittings, occupied, cache, seed_offset, reuse)
            contacts = network.approaches(a, b, p, fittings)[1]
            reservations = port_reservations(edge, p, fittings)
            receipt["reserved_ports"] = [c["id"] for c in reservations]
            full = {**p, "start": a["seat"], "end": b["seat"],
                    "start_direction": a["axis"], "end_direction": mul(b["axis"], -1),
                    "end_straight_mm": [a["min_straight_mm"], b["min_straight_mm"]],
                    "obstacles": p["obstacles"]+network.fitting_boxes(fittings),
                    "capsules": p.get("capsules", [])+occupied+reservations, "_contacts": contacts}
            if not geometry.eligible(full):
                count("axis_connector_bypass_unsupported_heading")
                return fallback(edge, p, fittings, occupied, cache, seed_offset, reuse)
            count("axis_connector_attempts")
            options = p["planner_options"]
            iteration_limit = options["max_iterations"]
            work_limit = options.get("max_search_work", 0) or 64*iteration_limit
            candidates = []
            with search_work_scope(work_limit) as work:
                try:
                    with scope(deadline=min(deadline, started+receipt["allocated_s"])):
                        full = prepared(full)
                        certified(full, receipt, candidates, iteration_limit)
                except SearchWorkExhausted:
                    receipt["termination"] = "work_limit"
                except IterationExhausted:
                    receipt["termination"] = "iteration_limit"
                except SearchStopped as stopped:
                    if stopped.reason == "cancelled":
                        raise
                    receipt["termination"] = "precheck_time_limit"
                finally:
                    receipt["search_work_used"] = work["used"]
                    receipt["precheck_elapsed_s"] = time.monotonic()-started
            check()  # outer edge, parent layout, or cancellation still governs
            count("axis_connector_iterations", receipt["iterations_used"])
            count("axis_connector_search_work", receipt["search_work_used"])
            if candidates:
                candidates = diverse(candidates, MAX_RETURNED, 2*p["radius_mm"]+p["min_straight_mm"])
                receipt["certified_candidates_returned"] = len(candidates)
                for candidate in candidates:
                    candidate["execution"]["axis_connector_budget"] = dict(receipt)
                count("axis_connector_hits")
                return candidates, dict(code="OK", connection=edge, axis_connector=receipt)
            left = deadline-time.monotonic()
            iterations_left = iteration_limit-receipt["iterations_used"]
            work_left = work_limit-receipt["search_work_used"]
            if left < .1:
                return failure(edge, receipt, "remaining_time_below_minimum")
            if iterations_left < 10:
                return failure(edge, receipt, "remaining_iterations_below_minimum")
            if work_left < 1:
                return failure(edge, receipt, "work_limit")
            receipt["fallback"] = True
            count("axis_connector_fallbacks")
            reduced = {**options, "time_limit_s": left,
                       "max_iterations": iterations_left, "max_search_work": work_left}
            receipt["fallback_options"] = reduced
            results, info = fallback(edge, {**p, "planner_options": reduced},
                                     fittings, occupied, cache, seed_offset, reuse)
            info["axis_connector"] = receipt
            for candidate in results:
                candidate["execution"]["axis_connector_precheck"] = receipt
            return results, info
    except SearchStopped as stopped:
        if stopped.reason == "cancelled":
            raise
        check()  # propagate parent expiry; translate only our edge deadline
        return failure(edge, receipt, "time_limit")

