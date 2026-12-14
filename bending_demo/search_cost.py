"""Nonnegative additive part of the common tube evaluation (orthogonal paths).

Global compactness and history-dependent self-collision stay in final validation.
The signed bend-plane update deliberately matches planner.fillet's YBC convention.
"""
import math

VERSION = 'tube-additive/2.3'

class TubeCost:
    def __init__(self, p):
        from evaluation import config, reference
        from planner import AXES, initial_normal
        self.p = p
        self._turn_table={};self._bend_bounds={}
        self.initial_plane = min(range(6), key=lambda i: sum(
            (a-b)**2 for a,b in zip(AXES[i], initial_normal(p['start_direction']))))
        self.cfg = config(p['evaluation']) if p.get('evaluation') else None
        if self.cfg:
            ref = p.get('search_reference') or reference([[p['start'], p['end']]])
            self.ref = ref
            c = self.cfg
            compact = c['compactness_weight'] if p.get('equipment_reference') else 0.
            factor = 1-c['regularity_weight']-compact
            self.length = factor*c['weights']['length']/ref['length_mm']
            self.bends = factor*c['weights']['bends']*(2*p['radius_mm']+p['min_straight_mm'])/ref['length_mm']
            self.sharp = factor*c['weights']['bends']/ref['count_scale']
            self.large_c = factor*c['weights']['large_c']/ref['count_scale']
            self.large_b = factor*c['weights']['large_b']/ref['count_scale']
        else:
            self.ref = None
            self.length, self.bends, self.large_c, self.large_b = 1., 30., 0., 0.
        if '_bend_cost_override' in p:self.bends=p['_bend_cost_override']

    def turn(self, direction, outgoing, plane, has_bend):
        key=(direction,outgoing,plane,has_bend)
        if key in self._turn_table:return self._turn_table[key]
        from planner import AXES, cross, signed_angle, mul, EPS
        normal = cross(AXES[direction], AXES[outgoing])
        left = signed_angle(AXES[plane], normal, AXES[direction])
        right = signed_angle(AXES[plane], mul(normal, -1), AXES[direction])
        use_left = abs(left) <= abs(right)+EPS
        roll = abs(math.degrees(left if use_left else right))
        normal = normal if use_left else mul(normal, -1)
        new_plane = min(range(6), key=lambda i: sum((a-b)**2 for a,b in zip(AXES[i],normal)))
        if self.cfg:
            c = self.cfg
            burden = lambda value, threshold: (max(0.,value-threshold)/threshold)**2
            # All graph bends are 90 degrees: the peak term is paid once,
            # while every bend contributes to the continuous total-C term.
            penalty = self.bends + .5*self.large_c*90./c['large_c_deg']
            if not has_bend:
                penalty += .5*self.large_c*self.ref['count_scale']*(90./c['large_c_deg'])**2
            if has_bend:
                penalty += self.large_b*burden(roll, c['large_b_deg'])
        else:
            penalty = self.bends + .1*roll + .05*90.
        self._turn_table[key]=(new_plane,penalty)
        return self._turn_table[key]

    def lower_bound(self,point,direction,end_direction):
        """Euclidean length plus a relaxed, obstacle-free minimum bend count.

        Every signed displacement needs an axis direction in the future path.
        Breadth-first search over just (heading, seen-direction mask) relaxes
        lengths, obstacles and turn-plane penalties, so it cannot overestimate.
        The tiny table belongs to this request, with no geometry cache lifetime.
        """
        from planner import dist
        from collections import deque
        delta=[b-a for a,b in zip(point,self.p['end'])]
        required=sum(1<<(2*k+(v<0)) for k,v in enumerate(delta) if abs(v)>1e-7)
        key=(direction,end_direction,required)
        if key not in self._bend_bounds:
            queue=deque([(direction,1<<direction,0)]);seen={(direction,1<<direction)}
            while queue:
                heading,mask,turns=queue.popleft()
                if heading==end_direction and mask&required==required:
                    self._bend_bounds[key]=turns;break
                for nxt in range(6):
                    if heading//2==nxt//2:continue
                    state=(nxt,mask|(1<<nxt))
                    if state not in seen:seen.add(state);queue.append((*state,turns+1))
        penalty=self.bends
        if self.cfg:
            # Omit the once-only peak charge for an admissible lower bound.
            penalty+=.5*self.large_c*90/self.cfg['large_c_deg']
        else:penalty+=.05*90
        turns=self._bend_bounds[key]
        bound=self.length*dist(point,self.p['end'])+penalty*turns
        # A full 90-degree R arc saves (2-pi/2)R against its axis-aligned
        # Manhattan displacement. For n future bends, L >= L1 - n*credit.
        # Substitute the minimum n only when its resulting coefficient is
        # nonnegative; otherwise the Euclidean bound remains the safe one.
        residual=penalty-self.length*(2-math.pi/2)*self.p['radius_mm']
        if residual>=0:
            bound=max(bound,self.length*sum(abs(v) for v in delta)+residual*turns)
        return bound

    def describe(self):
        return dict(version=VERSION, length_coefficient=self.length, bend_coefficient=self.bends,
            large_c_coefficient=self.large_c, large_b_coefficient=self.large_b,
            reference=self.ref, objective='evaluation additive terms' if self.cfg else 'legacy final tube score',
            excluded=['compactness', 'local_detour', 'fixed fitting/connection constants'],
            heuristic='max(Euclidean length + minimum bends, arc-adjusted Manhattan lower bound when bend residual is nonnegative)',
            angle_cost_policy='total_and_peak_c/2.0' if self.cfg else 'legacy',
            bend_cost_policy='radius_straight_effort/1.0' if self.cfg else 'legacy',
            b_angle_cost_policy='squared_excess/1.0' if self.cfg else 'legacy',
            sharp_bend_policy='per_bend_excess_square/1.0' if self.cfg else 'legacy',
            note='90-degree axis paths pay total C per bend and peak C once; sharp-bend effort and regularity are zero; full geometry and all preferences are checked afterwards')

    def candidate_cost(self, candidate):
        """Independent scoring from finished geometry, used by tests and audits."""
        if not self.cfg:
            return candidate['score']
        from evaluation import tube_metrics, c_angle_cost
        m = tube_metrics(candidate, self.p, self.cfg)
        return (self.length*m['length_mm'] + self.bends*m['bend_count'] + self.sharp*m['sharp_bend_burden'] +
                self.large_c*self.ref['count_scale']*c_angle_cost(m,self.cfg,self.ref)[0] +
                self.large_b*m['large_b_continuous_burden'])

def paid_straight(run, radius, has_bend):
    """Reserve the last R for a possible future bend; never charge negative length."""
    return max(0., run-radius*(1+has_bend))

def paid_position(point, direction, run, radius, has_bend):
    from planner import add, mul
    # Point through which all geometry has already been charged. The uncharged
    # remainder is a real continuous path from here to the final endpoint.
    offset = max(-radius, radius-run) if has_bend else -min(radius,run)
    return add(point, mul(direction, offset))
