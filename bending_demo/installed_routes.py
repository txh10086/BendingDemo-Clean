"""Deterministic spatial proposals for two already installed scan outlets.

Only the current socket poses and the occupied grids are inputs. The distance
probes rank proposals. They are NOT a collision certificate. Every accepted
curve must still pass the ordinary fillet, contact, tube and network checks.
"""
import itertools
import math

import numpy as np

from planning_control import check


def applicable(p):
    if ('centerline' in p or p.get('routing_style') == 'equipment_axes_90deg'
            or p.get('algorithm') not in ('auto', 'eit_star') or p.get('min_straight_mm') != 0
            or any(p.get('end_straight_mm', ())) or not p.get('point_cloud')):
        return False
    contacts = [c for c in p.get('_contacts', ()) if (c.get('scan_contact_region') or {}).get('basis')
                == 'declared_axial_socket_contact' and c.get('socket')]
    return all(any(np.linalg.norm(np.subtract(c['seat'], seat)) < 1e-6 for c in contacts)
               for seat in (p['start'], p['end']))


def unit(v):
    return v / np.linalg.norm(v)


def axis_probe(seat, axis, reach, grids, clearance, radius):
    """Find the first free interval before the straight lead meets a second wall."""
    from solid_geometry import points_distance
    step = max(min(g['size'] for g in grids), reach / 96)
    n = max(1, math.ceil(reach / step))
    distances = np.linspace(0., reach, n + 1)
    pts = seat + distances[:, None] * axis
    gaps = np.minimum.reduce([points_distance(pts, g) for g in grids]) - clearance
    free = np.flatnonzero(gaps > 1.e-5)
    if not len(free):
        return None, []
    first = int(free[0])
    # A bend cannot share the socket contact exemption of a straight.
    if gaps[-1] > 0:
        return float(distances[first]), []
    check()
    # Contact ends in occupied material. Sweep bends *before* its end.
    u = unit(np.cross(axis, [0., 0., 1.] if abs(axis[2]) < .9 else [1., 0., 0.]))
    v = np.cross(axis, u)
    ph = np.radians(np.arange(0, 360, 6))
    radial = np.cos(ph[:, None])*u + np.sin(ph[:, None])*v
    theta = np.radians(np.arange(0, 61, 2))
    delta = radius * (np.sin(theta)[None, :, None]*axis +
                      (1 - np.cos(theta))[None, :, None]*radial[:, None, :])
    options = []
    for i in free[:12]:
        check()
        pts = seat + distances[i]*axis + delta
        vals = np.minimum.reduce([points_distance(pts, g) for g in grids])
        vals = vals.reshape(len(ph), -1) - clearance
        margins = vals.min(axis=1)
        for j in np.flatnonzero(margins > 1.e-5):
            options.append((float(margins[j]), float(distances[i]), int(j)*6, radial[j]))
    options.sort(key=lambda row: (-row[0], row[1], row[2]))
    return float(distances[first]), options


def breakout(s, a, e, b, radius, options):
    """Turn out of an obstructed socket, then join the other outlet ray."""
    cosine = a @ b
    if abs(cosine) < .7:
        x, y = np.linalg.lstsq(np.array([a, -b]).T, e-s, rcond=None)[0]
    else:
        x = y = 0.
    # Keep distinct escape directions instead of exhausting the cap on
    # adjacent azimuths with practically identical clearance.
    sectors = []
    for option in options:
        if all(option[3] @ other[3] < .96 for other in sectors):
            sectors.append(option)
            if len(sectors) == 3:
                break
    # For two forward-projecting rays a short, gentle release is often
    # enough to regain the projected corner. Try this before a wide detour.
    projected = min(x, y) > 2*radius
    angles = (15, 20, 30, 45) if projected else (30, 20, 45)
    for angle, (margin, lead, azimuth, radial) in itertools.product(angles, sectors):
        theta = math.radians(angle)
        first = s + (lead + radius*math.tan(theta/2))*a
        away = math.cos(theta)*a + math.sin(theta)*radial
        meta = dict(family='scan_turn_window', tangent_mm=lead, turn_deg=angle,
                    azimuth_deg=azimuth, sampled_margin_mm=margin)
        if projected:
            for run, shift in itertools.product((.8, 1.5, 2.), (0., -1.)):
                next_pt = first + run*radius*away
                yield [s, first, next_pt, e+(y+shift*radius)*b, e], meta
        for run, tail in itertools.product((2., 4.), (3., 4.5, 6., 7.5)):
            yield [s, first, first+run*radius*away, e+tail*radius*b, e], meta


def square_legs(s, a, e, b, r, entry, exit_, grids):
    """Near-square U, L and skew paths, with small out-of-plane corrections."""
    delta = e - s
    cosine = a @ b
    if cosine > .9:
        # Prefer a transverse bridge, using the shorter outlet as the datum.
        if delta @ (a + b) < 0:
            for path, info in square_legs(e, b, s, a, r, exit_, entry, grids):
                yield path[::-1], info
            return
        transverse = delta - (delta @ (a+b))/(1+cosine)*a
        if np.linalg.norm(np.cross(a, transverse)) < r:
            return
        normal = unit(np.cross(a, transverse))
        span = np.linalg.norm(transverse)
        # With a long offset, keep a compact return and lean the long leg
        # gently away from the body. Choose the outside in the socket frame,
        # using the coarser grid so dense fitting scans do not dominate.
        if delta @ a > 3*r and 3*r < span <= 9*r:
            from point_cloud_contact import grid_arrays
            from solid_geometry import points_distance
            coarse = max(grids, key=lambda g: g['size'])
            _, centers = grid_arrays(coarse)
            if (np.mean(centers, axis=0)-s) @ normal > 0:
                normal = -normal
            run = delta @ a
            samples = s + np.linspace(2*r, run-.5*r, 32)[:, None]*a
            free = min(float(points_distance(samples, g).min()) for g in grids)
            across = unit(np.cross(normal, a))
            if across @ delta < 0:
                across = -across
            near = s+(entry+.3*r)*a
            last = e+(exit_+1.25*r)*b
            base = s+(run+1.2*r)*a
            if free > 1.5*r:
                yield [s, base, last, e], dict(family='compact_bridge')
            else:
                # A close obstacle on the long ray calls for an earlier
                # cross-over. Let the opposite ray pay for its larger trim.
                if free >= .6*r:
                    vertex = base+r*(.5*normal-.2*across)
                    yield [s, near, vertex, last, e], dict(family='outer_bridge')
                shoulder = s+(entry+.4*r)*a
                far = e+max(2*r, exit_+1.4*r)*b
                for spread in (.4, .2, 0.):
                    vertex = s+(run+.8*r)*a+r*(.8*normal-spread*across)
                    yield [s, shoulder, vertex, far, e], dict(family='outer_bridge')
        for extra in (.2, .5, 1.):
            tail = exit_ + (1+extra)*r
            reach = delta @ (a+b)/(1+cosine) + tail
            near = s+(entry+.3*r)*a
            last = e+tail*b
            for shift in (0., -.25, .25, -.5, .5):
                vertex = s+(reach+shift*r)*a
                yield [s, vertex, last, e], dict(family='transverse_bridge')
            offsets = (.25, -.25, .5, -.5, .8, -.8, 1.2, -1.2) if span <= 9*r else ()
            for offset in offsets:
                vertex = s+reach*a + offset*r*normal
                yield [s, near, vertex, last, e], dict(family='offset_bridge')
            # Lift a long bridge over the body, leaving both end axes fixed.
            if extra == .2 and span > 4*r:
                outward = unit(a+b)
                for height, side, arm in itertools.product((2., 3.), (0., 1., -1.), (2., 3., 4.)):
                    left = s + (reach-tail+arm*r)*a
                    right = e + arm*r*b
                    apex = (left+right)/2 + r*(height*outward+side*normal)
                    yield [s, left, apex, right, e], dict(family='raised_bridge')
    elif abs(cosine) < .7:
        x, y = np.linalg.lstsq(np.array([a, -b]).T, delta, rcond=None)[0]
        if min(x, y) < r:
            return
        first, last = s+x*a, e+y*b
        if np.linalg.norm(first-last) < 2*r:
            if np.linalg.norm(first-last) < 1.e-7:
                yield [s, first, e], dict(family='one_bend_ray_intersection')
            A, B = s+(entry+.25*r)*a, e+(exit_+.25*r)*b
            short = [[s, A, last, e], [s, first, B, e]]
            split = [s, A, (first+last)/2, B, e]
            if np.linalg.norm(first-last) > .25*r:
                short[:0] = [split, [s, s+.5*x*a, e+(y-r)*b, e],
                             [s, s+(x-r)*a, e+.5*y*b, e]]
            else:
                short.append(split)
            for p in short:
                yield p, dict(family='projected_elbow')
            normal = unit(np.cross(a,b))
            for step in (.15, .3, .5, .75):
                for direction in (normal, -normal, a, -a, b, -b):
                    yield [s, A, (first+last)/2 + step*r*direction, B, e], dict(family='offset_elbow')
        else:
            for h, k in itertools.product((0., .25, -.25, .5, -.5, 1.), repeat=2):
                yield [s, first+h*r*a, last+k*r*b, e], dict(family='skew_bridge')


def extensions(s, a, e, b, r):
    """Grow theoretical endpoint rays independently for divergent sockets."""
    sizes = (1.4, 1.6, 1.8, 2.2, 2.6, 3., 3.6, 4.4, 5.2, 6., 7.2, 8.6, 10., 11.6, 13.6, 16.)
    for h, k in sorted(itertools.product(sizes, repeat=2), key=sum):
        yield [s, s+h*r*a, e+k*r*b, e], dict(family='scaled_outlet_rays')


def proposals(p, receipt):
    s, e = np.array(p['start']), np.array(p['end'])
    a, b = np.array(p['start_direction']), -np.array(p['end_direction'])
    r = p['radius_mm']
    clearance = p['diameter_mm']/2 + p['clearance_mm']
    grids = [o['geometry'] for o in p['obstacles'] if o.get('geometry', {}).get('type') == 'voxel_grid']
    if not grids:
        return
    limits = []
    receipt['outlet_probes'] = []
    for seat, axis, target, other, reverse in ((s, a, e, b, False), (e, b, s, a, True)):
        check()
        contact = next(c for c in p['_contacts'] if c.get('socket') and
                       (c.get('scan_contact_region') or {}).get('basis') == 'declared_axial_socket_contact'
                       and np.linalg.norm(np.subtract(c['seat'], seat)) < 1.e-6)
        free, turns = axis_probe(seat, axis, contact['contact_length'], grids, clearance, r)
        limits.append(contact['contact_length'] if free is None else free)
        receipt['outlet_probes'].append(dict(socket=contact['socket'], first_free_mm=free,
            turn_leads_mm=sorted({v[1] for v in turns}), directions=len(turns)))
        if turns:
            for path, meta in breakout(seat, axis, target, other, r, turns):
                yield np.array(path[::-1] if reverse else path).tolist(), dict(meta, socket=contact['socket'])
    for path, meta in itertools.chain(square_legs(s, a, e, b, r, *limits, grids), extensions(s, a, e, b, r)):
        yield np.array(path).tolist(), meta

