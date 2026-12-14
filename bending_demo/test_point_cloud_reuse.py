"""Query reuse must preserve real FCL clearances and owned contact boundaries."""
import copy
import gc
import json
import threading
import unittest
import weakref
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from point_cloud_contact import assigned, grid_arrays, outside_geometry
from solid_geometry import freeze, segment_distance, translated_geometry


def cloud():
    return freeze(dict(type='voxel_grid', origin=[0, 0, 0], size=2,
                       cells=[[0, 0, 0], [5, 0, 0]]))


def region(x=1, radius=2):
    return dict(center=[x, 1, 1], axis=[0, 0, 1], radius_mm=radius,
                axial_min_mm=-2, axial_max_mm=2)


def distance(geometry):
    return segment_distance([5, 1, 1], [5, 1, 2], geometry)


class PointCloudReuseTests(unittest.TestCase):
    def test_same_context_reuses_arrays_masks_view_and_real_native_handle(self):
        # Removing reuse must fail while the native distance remains literal 5mm.
        geometry, contact = cloud(), region()
        cells, centers = grid_arrays(geometry)
        mask = assigned(geometry, centers, contact)
        view = outside_geometry(geometry, [contact])
        self.assertEqual(mask.tolist(), [True, False])
        self.assertAlmostEqual(distance(view), 5.)
        handle = view._handle
        for _ in range(6):
            arrays = grid_arrays(geometry)
            self.assertIs(arrays[0], cells)
            self.assertIs(arrays[1], centers)
            self.assertIs(assigned(geometry, centers, dict(contact)), mask)
            self.assertIs(outside_geometry(geometry, [dict(contact)]), view)
            self.assertAlmostEqual(distance(view), 5.)
            self.assertIs(view._handle, handle)

    def test_reused_arrays_and_masks_cannot_change_later_queries(self):
        geometry = cloud()
        cells, centers = grid_arrays(geometry)
        mask = assigned(geometry, centers, region())
        for array in (cells, centers, mask):
            self.assertFalse(array.flags.writeable)
            with self.assertRaises(ValueError):
                array.flat[0] = 99
            with self.assertRaises(ValueError):
                array.setflags(write=True)

    def test_region_iterators_and_permutations_keep_exact_union(self):
        geometry = cloud()
        # Consuming an iterator to construct its cache key must not lose it.
        view = outside_geometry(geometry, iter([region()]))
        self.assertAlmostEqual(distance(view), 5.)
        self.assertIs(view, outside_geometry(geometry, [region(), region()]))
        self.assertIsNone(outside_geometry(geometry, iter([region(), region(11)])))
        self.assertIsNone(outside_geometry(geometry, [region(11), region()]))

    def test_region_contents_and_whole_cube_boundary_control_exemption(self):
        geometry, contact = cloud(), region()
        first = outside_geometry(geometry, [contact])
        self.assertAlmostEqual(distance(first), 5.)
        contact['center'][0] = 11
        other = outside_geometry(geometry, [contact])
        self.assertAlmostEqual(distance(other), 3.)
        contact['center'][0] = 1
        contact['radius_mm'] = 1  # Center fits, but cube corners do not.
        self.assertAlmostEqual(distance(outside_geometry(geometry, [contact])), 3.)
        contact['radius_mm'] = 2
        contact['axial_max_mm'] = 1  # Full cube circumsphere no longer fits.
        self.assertAlmostEqual(distance(outside_geometry(geometry, [contact])), 3.)
        contact['axial_max_mm'] = 2
        contact['axial_min_mm'] = -1
        self.assertAlmostEqual(distance(outside_geometry(geometry, [contact])), 3.)
        contact = region(x=3)
        contact.update(axis=[1, 0, 0], axial_min_mm=-4, axial_max_mm=4)
        self.assertAlmostEqual(distance(outside_geometry(geometry, [contact])), 5.)
        contact['axis'] = [0, 0, 1]
        self.assertAlmostEqual(distance(outside_geometry(geometry, [contact])), 3.)

    def test_new_geometry_and_mutable_inputs_do_not_inherit_stale_queries(self):
        geometry = cloud()
        original = outside_geometry(geometry, [region()])
        shifted = translated_geometry(geometry, [20, 0, 0])
        self.assertAlmostEqual(distance(outside_geometry(shifted, [region()])), 15.)
        self.assertIsNot(grid_arrays(shifted)[1], grid_arrays(geometry)[1])
        raw = json.loads(json.dumps(geometry))
        self.assertAlmostEqual(distance(outside_geometry(raw, [region()])), 5.)
        raw['cells'][1][0] = 10
        self.assertAlmostEqual(distance(outside_geometry(raw, [region()])), 15.)
        with_error = freeze({**geometry, 'error_mm': 1.})
        # Padding prevents association and expands the first cell to x=3.
        self.assertAlmostEqual(distance(outside_geometry(with_error, [region()])), 2.)
        self.assertAlmostEqual(distance(original), 5.)

    def test_concurrent_queries_reuse_one_view_and_isolate_distinct_regions(self):
        geometry, other = cloud(), cloud()
        barrier = threading.Barrier(8)

        def query(index):
            barrier.wait()
            own = geometry if index < 4 else other
            x = 1 if index % 2 == 0 else 11
            view = outside_geometry(own, [region(x)])
            return own, x, view, distance(view)

        with ThreadPoolExecutor(max_workers=8) as pool:
            answers = list(pool.map(query, range(8)))
        for owner in (geometry, other):
            for x, expected in ((1, 5.), (11, 3.)):
                same = [answer for answer in answers if answer[0] is owner and answer[1] == x]
                self.assertIs(same[0][2], same[1][2])
                for answer in same:
                    self.assertAlmostEqual(answer[3], expected)
        self.assertIsNot(answers[0][2], answers[4][2])

    def test_cache_does_not_change_json_deepcopy_or_keep_owner_alive(self):
        geometry = cloud()
        before = json.dumps(geometry, sort_keys=True)
        self.assertIs(outside_geometry(geometry, []), geometry)
        self.assertIs(outside_geometry(geometry, [region(radius=1)]), geometry)
        view = outside_geometry(geometry, [region()])
        self.assertAlmostEqual(distance(view), 5.)
        self.assertEqual(json.dumps(geometry, sort_keys=True), before)
        self.assertIs(copy.deepcopy(geometry), geometry)
        owner_ref, view_ref, handle_ref = weakref.ref(geometry), weakref.ref(view), weakref.ref(view._handle)
        del view, geometry
        gc.collect()
        self.assertIsNone(owner_ref())
        self.assertIsNone(view_ref())
        self.assertIsNone(handle_ref())

    def test_changing_regions_does_not_retain_unbounded_native_views(self):
        geometry = cloud()
        references = []
        for i in range(40):
            view = outside_geometry(geometry, [region(radius=2 + i / 100)])
            self.assertAlmostEqual(distance(view), 5.)
            references.append(weakref.ref(view._handle))
        del view
        gc.collect()
        self.assertLessEqual(sum(ref() is not None for ref in references), 8)
        # Evicted entries reconstruct the same physical result.
        self.assertAlmostEqual(distance(outside_geometry(geometry, [region()])), 5.)


if __name__ == '__main__':
    unittest.main()
