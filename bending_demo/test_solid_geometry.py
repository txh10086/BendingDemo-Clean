"""Engineering regression: lost free space, solid interiors and all entry points."""
import copy
import json
import math
import random
import unittest
from unittest.mock import patch
import numpy as np

import solid_geometry as solid
from planner import validate, fillet, GeometryError, InputError, segment_hits_box, expanded
from collision import environment, clear_segment, segment_box_distance, paint_solid, pipe_clearance
from fittings import box_overlap


def cylinder_task():
    return dict(start=[9,9,-40],end=[9,9,40],start_direction=[0,0,1],end_direction=[0,0,1],
        diameter_mm=2,wall_mm=.2,radius_mm=5,min_straight_mm=5,clearance_mm=.5,
        obstacles=[dict(id='cylinder',min=[-10,-10,-10],max=[10,10,10],
            geometry=dict(type='cylinder',a=[0,0,-10],b=[0,0,10],radius=10))])


def voxel_mesh(cells, step=10):
    """Boundary of grid cells, triangulated with outward orientation; test fixture."""
    vertices=[];faces=[];index={}
    corners=[((-1,0,0),[(0,0,0),(0,0,1),(0,1,1),(0,1,0)]),
             ((1,0,0),[(1,0,0),(1,1,0),(1,1,1),(1,0,1)]),
             ((0,-1,0),[(0,0,0),(1,0,0),(1,0,1),(0,0,1)]),
             ((0,1,0),[(0,1,0),(0,1,1),(1,1,1),(1,1,0)]),
             ((0,0,-1),[(0,0,0),(0,1,0),(1,1,0),(1,0,0)]),
             ((0,0,1),[(0,0,1),(1,0,1),(1,1,1),(0,1,1)])]
    for cell in sorted(cells):
        for normal,quad in corners:
            if tuple(cell[k]+normal[k] for k in range(3)) in cells:continue
            ids=[]
            for corner in quad:
                point=tuple((cell[k]+corner[k])*step for k in range(3))
                if point not in index:index[point]=len(vertices);vertices.append(point)
                ids.append(index[point])
            faces.extend([(ids[0],ids[1],ids[2]),(ids[0],ids[2],ids[3])])
    return dict(type='mesh',vertices=vertices,triangles=faces)


class SolidGeometryTests(unittest.TestCase):
    def test_round_body_releases_aabb_corner_but_keeps_collisions(self):
        raw=cylinder_task();p=validate(raw)
        result=fillet([p['start'],p['end']],p)
        self.assertEqual(result['bend_count'],0)
        self.assertTrue(clear_segment(p['start'],p['end'],environment(p,1.51)))
        old=copy.deepcopy(raw);old['obstacles'][0].pop('geometry')
        with self.assertRaises(GeometryError):fillet([p['start'],p['end']],validate(old))
        self.assertAlmostEqual(pipe_clearance(result,p),math.hypot(9,9)-10-1.01,places=6)

    def test_cylinder_point_distance_matches_analytic_solid(self):
        rng=random.Random(47);g=validate(cylinder_task())['obstacles'][0]['geometry']
        points=[[rng.uniform(-20,20) for _ in range(3)] for _ in range(100)]
        got=solid.points_distance(points,g)
        for p,d in zip(points,got):
            expected=math.hypot(max(0,math.hypot(*p[:2])-10),max(0,abs(p[2])-10))
            self.assertAlmostEqual(d,expected,places=5)

    def test_tangent_clearance_and_complete_interior_are_rejected(self):
        p=validate(cylinder_task());o=expanded(p['obstacles'][0],1.5)
        for a,b in [([11.5,0,-5],[11.5,0,5]),([0,0,-3],[0,0,3]),([-20,0,0],[20,0,0])]:
            self.assertTrue(segment_hits_box(a,b,o))
        self.assertFalse(segment_hits_box([11.501,0,-5],[11.501,0,5],o))

    def test_geometry_error_is_part_of_clearance(self):
        raw=cylinder_task();raw['obstacles'][0]['geometry']['error_mm']=.5
        raw['obstacles'][0]['min']=[-10.5,-10.5,-10.5];raw['obstacles'][0]['max']=[10.5,10.5,10.5]
        p=validate(raw)
        self.assertAlmostEqual(segment_box_distance([12,0,0],[12,0,0],p['obstacles'][0]),1.5,places=6)

    def test_nonconvex_mesh_preserves_a_real_open_notch(self):
        cells={(x,y,0) for x,y in [(0,0),(1,0),(2,0),(0,1),(2,1),(0,2),(2,2)]}
        g=solid.validate_geometry(voxel_mesh(cells));a,b=[15,12,5],[15,28,5]
        self.assertAlmostEqual(solid.segment_distance(a,b,g),2,places=5)
        self.assertEqual(solid.segment_distance([5,12,5],[5,28,5],g),0)
        self.assertEqual(solid.segment_distance([-5,15,5],[35,15,5],g),0)
        box=dict(id='U',min=[0,0,0],max=[30,30,10],geometry=g)
        self.assertFalse(segment_hits_box(a,b,expanded(box,1)))

    def test_mesh_wholly_inside_object_is_not_free(self):
        g=solid.validate_geometry(voxel_mesh({(0,0,0)}))
        self.assertEqual(solid.segment_distance([3,3,3],[7,7,7],g),0)
        self.assertEqual(solid.pair_distance({'geometry':g},{'min':[3,3,3],'max':[4,4,4]}),0)

    def test_detached_mesh_shell_containment_is_not_missed(self):
        outer=solid.validate_geometry(voxel_mesh({(0,0,0)},10))
        shells=voxel_mesh({(0,0,0)},2)
        shells['vertices']=[tuple(v+20 for v in p) for p in shells['vertices']]
        inner=voxel_mesh({(0,0,0)},2);n=len(shells['vertices'])
        shells['vertices'] += [tuple(v+4 for v in p) for p in inner['vertices']]
        shells['triangles'] += [tuple(v+n for v in tri) for tri in inner['triangles']]
        detached=solid.validate_geometry(shells)
        self.assertEqual(solid.pair_distance({'geometry':outer},{'geometry':detached}),0)

    def test_mesh_translation_moves_the_bvh_and_preserves_original(self):
        first=solid.validate_geometry(voxel_mesh({(0,0,0)}))
        self.assertEqual(solid.segment_distance([5,5,5],[5,5,5],first),0)
        second=solid.translated_geometry(first,[100,20,-30])
        self.assertEqual(solid.segment_distance([105,25,-25],[105,25,-25],second),0)
        self.assertGreater(solid.segment_distance([5,5,5],[5,5,5],second),80)
        self.assertEqual(solid.geometry_bounds(first),([0,0,0],[10,10,10]))

    def test_open_mesh_and_inconsistent_normals_fall_back_to_full_box(self):
        mesh=voxel_mesh({(0,0,0)})
        for change in ('open','flipped'):
            bad=copy.deepcopy(mesh)
            if change=='open':bad['triangles'].pop()
            else:bad['triangles'][0]=bad['triangles'][0][::-1]
            obstacle=solid.explicit_obstacle(dict(id='bad',min=[0,0,0],max=[10,10,10]),{'geometry':bad})
            self.assertNotIn('geometry',obstacle);self.assertIn('geometry_fallback',obstacle)
            self.assertTrue(segment_hits_box([4,4,4],[6,6,6],obstacle))

    def test_bad_mesh_cannot_shrink_its_fallback_box(self):
        mesh=voxel_mesh({(0,0,0)});mesh['triangles'].pop()
        with self.assertRaises(InputError):
            solid.explicit_obstacle(dict(id='bad',min=[0,0,0],max=[1,1,1]),{'geometry':mesh})

    def test_invalid_indices_and_nonfinite_coordinates_are_rejected(self):
        mesh=voxel_mesh({(0,0,0)});mesh['triangles'][0]=(0,1,999)
        with self.assertRaises(InputError):solid.validate_geometry(mesh)
        raw=cylinder_task();raw['obstacles'][0]['geometry']['a'][0]=float('nan')
        with self.assertRaises(InputError):validate(raw)

    def test_bvh_native_and_python_import_reject_crossing_shells(self):
        first=voxel_mesh({(0,0,0)});second=voxel_mesh({(0,0,0)})
        n=len(first['vertices']);first['vertices']+= [tuple(v+4 for v in point) for point in second['vertices']]
        first['triangles'] += [tuple(v+n for v in tri) for tri in second['triangles']]
        obstacle=solid.explicit_obstacle(dict(id='crossing',min=[0,0,0],max=[14,14,14]),{'geometry':first})
        self.assertNotIn('geometry',obstacle);self.assertIn('相交',obstacle['geometry_fallback'])

    def test_immutable_shape_and_changed_input_do_not_share_stale_geometry(self):
        raw=cylinder_task();first=validate(raw);g=first['obstacles'][0]['geometry']
        self.assertIs(copy.deepcopy(g),g)
        with self.assertRaises(TypeError):g['radius']=1
        raw['obstacles'][0]['geometry']['radius']=1
        second=validate(raw)
        self.assertEqual(segment_box_distance([5,0,0],[5,0,0],first['obstacles'][0]),0)
        self.assertAlmostEqual(segment_box_distance([5,0,0],[5,0,0],second['obstacles'][0]),4,places=6)
        self.assertEqual(json.loads(json.dumps(first))['obstacles'][0]['geometry']['radius'],10)

    def test_graph_cannot_silently_use_the_old_box_dll(self):
        from graph_collision import checker,NativeEnvironment
        p=validate(cylinder_task());env=environment(p,1.51);query,name=checker(env)
        self.assertIn('FCL',name);self.assertTrue(query(p['start'],p['end']))
        with self.assertRaises(RuntimeError):NativeEnvironment(env)

    def test_theta_voxel_occupancy_uses_the_solid(self):
        p=validate(cylinder_task());obstacle=environment(p,.5)[0]
        matrix=np.ones((1,1,1),dtype=np.int8);paint_solid(matrix,[9,9,0],.1,obstacle)
        self.assertEqual(matrix[0,0,0],1)
        paint_solid(matrix,[0,0,0],.1,obstacle);self.assertEqual(matrix[0,0,0],0)

    def test_fitting_overlap_uses_physical_shapes(self):
        cylinder=validate(cylinder_task())['obstacles'][0]
        corner=dict(min=[8,8,-2],max=[9,9,2]);inside=dict(min=[0,0,-2],max=[1,1,2])
        self.assertFalse(box_overlap(cylinder,corner,.5));self.assertTrue(box_overlap(cylinder,inside,.5))
        tangent=dict(min=[10.5,-1,-1],max=[12,1,1])
        self.assertTrue(box_overlap(cylinder,tangent,.5))

    def test_scene_details_keepouts_and_cad_fallback_are_kept(self):
        from scenes import build_scene
        p=validate(build_scene({'id':'dual_cylinder'})['task'])
        # Tie rods protrude beyond the circular barrel but were inside its AABB.
        can=next(o for o in p['obstacles'] if o['id'].startswith('long-can1 '))
        self.assertTrue(segment_hits_box([200,58,298],[250,58,298],can))
        p=validate(build_scene({'id':'service_slot','parameters':{'maintenance_margin_mm':10}})['task'])
        self.assertTrue(any(o['id'].startswith('maintenance-zone') and 'geometry' not in o for o in p['obstacles']))
        p=validate(build_scene({'id':'cad_reference'})['task'])
        self.assertTrue(any('rotork' in x['id'] for x in p['collision_geometry']['fallbacks']))

    def test_scene_input_cannot_replace_authored_shapes(self):
        from scenes import build_scene
        p=validate(build_scene({'id':'compact_front'})['task'])
        raw=json.loads(json.dumps(p))
        for o in raw['obstacles']:o.pop('geometry',None)
        replay=validate(raw)
        self.assertEqual(replay['collision_geometry']['shaped_obstacles'],p['collision_geometry']['shaped_obstacles'])
        self.assertEqual(replay['scene_geometry_sha256'],p['scene_geometry_sha256'])

    def test_plain_box_inputs_keep_the_old_contract(self):
        o=dict(id='box',min=[0,0,0],max=[10,10,10])
        self.assertTrue(segment_hits_box([-1,0,0],[0,0,0],o))
        self.assertAlmostEqual(segment_box_distance([12,12,0],[12,12,10],o),math.sqrt(8))

    def test_ompl_worker_uses_the_same_corner_clearance(self):
        from algorithms import WORKER
        from planning_control import process
        p=validate(cylinder_task());env=environment(p,.61)
        for algorithm in ('rrt_connect','eit_star'):
            request=dict(algorithm=algorithm,start=[8,8,-5],end=[8,8,5],bounds=[[7.9,7.9,-5.1],[8.1,8.1,5.1]],
                         boxes=env,capsules=[],seed=23,time_limit_s=.25,max_iterations=6000,range_mm=20)
            proc=process([str(WORKER)],json.dumps(request),5)
            self.assertEqual(proc.returncode,0,proc.stderr)
            result=json.loads(proc.stdout)
            self.assertTrue(result['exact_solution'],result)
            self.assertEqual(result['shaped_obstacles'],1);self.assertIn('FCL',result['collision_backend'])
            for path in result['paths']:
                self.assertTrue(all(clear_segment(a,b,env) for a,b in zip(path,path[1:])))


if __name__=='__main__':unittest.main()
