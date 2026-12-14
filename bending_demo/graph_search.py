"""Small bounded A*/Dijkstra kernel for the two local tube state graphs.

Edges are (target, nonnegative cost, reconstruction data, validation callback).
Cheap dominance and admissible bounds precede expensive geometry checks. An
incumbent is used only after accept_goal validates its complete physical tube.
This is local engineering code inspired by bounded-work search, not C-HD.
"""
import heapq
import math
import time
from planning_control import (check, count, observe_ms, timed, search_work_scope,
                              charge_search_work, SearchWorkExhausted, SearchStopped)

@timed('graph_search')
def shortest_path(source, target, neighbours, heuristic, q, accept_goal=None):
    started = q.get('_search_started', time.perf_counter())
    method = q.get('search_method', 'astar')
    pruning = q.get('search_pruning', True)
    # A node's lower bound is immutable during this search. Bound pruning and
    # queue insertion otherwise evaluate the same geometric bound twice.
    from functools import lru_cache
    h = (lambda _: 0.) if method == 'dijkstra' else lru_cache(maxsize=100000)(heuristic)
    stats = dict(expanded_states=0, generated_edges=0, discovered_states=1,
                 heap_pushes=1, heap_pops=0, stale_pops=0, dominated_edges=0,
                 bound_pruned_edges=0, edge_checks=0, rejected_edges=0,
                 rejected_goals=0, accepted_goals=0, frontier_peak=1)
    # Immutable labels keep a validated incumbent independent of later reopenings.
    labels = [(source, 0., None, None)]
    history_limit=q.get('_history_labels',1)
    active={source:[(0.,0)]}
    best = {source: 0.}; seen = {source}
    heap = [(h(source), 0., 0)]
    bound = math.inf; incumbent = None; heap_seconds = 0.; first_solution_ms=None
    status = 'no_route'; budget_reason = None
    work_limit = q.get('max_search_work', 0) or 64*q['max_iterations']
    def chain(index):
        out = []
        while labels[index][2] is not None:
            node, value, parent, data = labels[index]
            out.append((node, data)); index = parent
        return list(reversed(out))
    def expired():
        return q.get('time_limit_s') is not None and time.perf_counter()-started >= q['time_limit_s']
    with search_work_scope(work_limit) as work:
        try:
            while heap:
                check()
                if expired() or stats['expanded_states'] >= q['max_iterations']:
                    budget_reason = 'time_limit' if expired() else 'iteration_limit'
                    status = 'budget_exhausted'; break
                clock = time.perf_counter(); f, g, index = heapq.heappop(heap)
                heap_seconds += time.perf_counter()-clock; stats['heap_pops'] += 1
                node = labels[index][0]
                if node==target:
                    if incumbent is None:incumbent,bound=chain(index),g
                    status='goal_reached';break
                if (g > best.get(node, math.inf) if history_limit==1 else index not in {i for _,i in active.get(node,[])}):
                    stats['stale_pops'] += 1; continue
                if pruning and f > bound+1e-10:
                    status = 'bound_complete'; break
                stats['expanded_states'] += 1
                for nxt, weight, data, validate in neighbours(node):
                    check()
                    if expired():
                        budget_reason = 'time_limit'
                        status = 'budget_exhausted'; break
                    charge_search_work()
                    stats['generated_edges'] += 1
                    if nxt not in seen:
                        seen.add(nxt); stats['discovered_states'] += 1
                    if not math.isfinite(weight) or weight < 0:
                        raise ValueError('Search edges must have finite nonnegative costs')
                    ng = g+weight
                    entries=active.get(nxt,[]) if history_limit>1 else ()
                    dominated=(ng>=best.get(nxt,math.inf) if history_limit==1 else len(entries)>=history_limit and ng>=entries[-1][0])
                    if nxt != target and dominated:
                        stats['dominated_edges'] += 1; continue
                    if pruning and ng+h(nxt) > bound+1e-10:
                        stats['bound_pruned_edges'] += 1; continue
                    stats['edge_checks'] += 1
                    if validate is not None and not validate():
                        stats['rejected_edges'] += 1; continue
                    if nxt == target:
                        if ng >= bound:
                            continue
                        candidate = chain(index)+[(nxt,data)]
                        if accept_goal is not None and not accept_goal(candidate):
                            stats['rejected_goals'] += 1; continue
                        incumbent, bound = candidate, ng
                        if first_solution_ms is None:first_solution_ms=(time.perf_counter()-started)*1000
                        stats['accepted_goals'] += 1
                        # Even without bound pruning, goal extraction terminates
                        # ordinary A*. Insert a marker for a fair baseline.
                        if not pruning:
                            labels.append((target,ng,index,data)); idx=len(labels)-1
                            clock=time.perf_counter();heapq.heappush(heap,(ng,ng,idx))
                            heap_seconds+=time.perf_counter()-clock;stats['heap_pushes']+=1
                        continue
                    best[nxt] = ng
                    labels.append((nxt,ng,index,data)); idx=len(labels)-1
                    if history_limit>1:active[nxt]=sorted(entries+[(ng,idx)])[:history_limit]
                    clock=time.perf_counter();heapq.heappush(heap,(ng+h(nxt),ng,idx))
                    heap_seconds+=time.perf_counter()-clock;stats['heap_pushes']+=1
                    stats['frontier_peak']=max(stats['frontier_peak'],len(heap))
                if status == 'budget_exhausted':
                    break
                if not pruning and heap and labels[heap[0][2]][0] == target:
                    status='goal_reached';break
            else:
                status='goal_reached' if incumbent is not None else 'no_route'
        except SearchWorkExhausted:
            status='work_budget_exhausted';budget_reason='work_limit'
        except SearchStopped as ex:
            if ex.reason=='cancelled':raise
            status='budget_exhausted';budget_reason='time_limit'
        finally:
            for name,value in stats.items():
                if name!='frontier_peak':count('search_'+name,value)
            count('search_work_units',work['used'])
            observe_ms('search_heap',heap_seconds*1000)
    stats.update(backend='local.bounded_'+method, version='1.2', termination=status,budget_reason=budget_reason,
                 graph_cost=bound if incumbent is not None else None,
                 work_units=work['used'], work_limit=work_limit,
                 heap_ms=round(heap_seconds*1000,3),
                 first_solution_ms=round(first_solution_ms,3) if first_solution_ms is not None else None,
                 backend_elapsed_s=time.perf_counter()-started,
                 optimality_scope='finite relaxed state graph only; history-dependent constraints are postchecked',
                 history_labels=history_limit,
                 pruning=pruning, complete_search=status in ('goal_reached','bound_complete','no_route'))
    return incumbent, stats
