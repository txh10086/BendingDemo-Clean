"""Owned scan association must never turn into a free routing hole."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np

import point_cloud as pc
from test_point_cloud import ply
from network_planner import normalize, approaches
from fitting_catalog import mounted, validation_fittings
from fittings import fitting_layout_valid
from collision import contact_allows
from planner import expanded, segment_hits_box, InputError
from point_cloud_contact import fitting_check, segment_outside_distance, fitting_outside_gap


class PointCloudContactTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(pc, 'ROOT', Path(self.tmp.name));self.patch.start()
        self.points = [[6,0,18],[126,0,18],[80,50,30]]
        self.raw = dict(ports=[dict(id=f'P{i+1}',position=[120*i,0,0],axis=[0,0,1],
                                  owner='point-cloud',scan_contact_mode='existing_fitting') for i in range(2)],
                        diameter_mm=8,clearance_mm=6,fitting_catalog='swagelok-316-rt/2.0')
        self.load()

    def tearDown(self):
        self.patch.stop();self.tmp.cleanup()

    def load(self, mode='surface_voxels'):
        self.raw['point_cloud'] = pc.import_ply(ply(self.points),units='mm',mode=mode,voxel_mm=2,padding_mm=.5)
        self.p,self.catalogue = normalize(self.raw)
        self.fits = [next(mounted(x,self.catalogue,'union')) for x in self.p['ports']]
        self.cloud = self.p['obstacles'][0]

    def test_existing_fitting_passes_only_with_explicit_association(self):
        before = pc.asset_bytes(self.raw['point_cloud']['asset_id'],'collision.json')
        self.assertTrue(fitting_layout_valid(self.fits,self.p))
        self.assertTrue(fitting_layout_valid(validation_fittings(self.fits),self.p))
        old = copy.deepcopy(self.raw)
        for port in old['ports']:port.pop('scan_contact_mode')
        oldp,_ = normalize(old)
        self.assertFalse(fitting_layout_valid(self.fits,oldp))
        self.assertEqual(before,pc.asset_bytes(self.raw['point_cloud']['asset_id'],'collision.json'))

    def test_convex_hull_is_not_punched_open(self):
        self.load('convex_hull')
        self.assertFalse(fitting_layout_valid(self.fits,self.p))
        self.assertEqual(fitting_check(self.fits[0],self.cloud,self.p)['reason'],'requires_surface_voxels')

    def test_normalized_region_is_recomputed_and_wrong_owner_is_rejected(self):
        restored = json.loads(json.dumps(self.p))
        restored['ports'][0]['scan_contact_region']['radius_mm']=9000
        q,_=normalize(restored)
        self.assertEqual(q['ports'][0]['scan_contact_region'],self.p['ports'][0]['scan_contact_region'])
        bad=copy.deepcopy(self.raw);bad['ports'][0]['owner']='another-device'
        with self.assertRaises(InputError):normalize(bad)

    def test_only_own_socket_lead_can_share_scan_cells(self):
        a,b=[f['ports'][1] for f in self.fits]
        contacts=approaches(a,b,self.p,self.fits)[1]
        box={**expanded(self.cloud,10.01),'id':self.cloud['id']}
        end=np.asarray(a['seat'])+np.asarray(a['axis'])*25
        self.assertTrue(segment_hits_box(a['seat'],end,box))
        self.assertTrue(contact_allows(a['seat'],end,box,contacts))
        # A transverse crossing inside the very same associated cells is blocked.
        self.assertFalse(contact_allows([-20,0,18],[20,0,18],box,contacts))
        # Nor can an unrelated tube borrow another connection's socket contact.
        first=[x for x in contacts if x.get('socket')==a['id']]
        self.assertFalse(contact_allows(b['seat'],np.asarray(b['seat'])+[0,0,25],box,first))
        self.assertFalse(contact_allows(a['seat'],[0,0,0],box,contacts))

    def test_external_obstacles_and_unmounted_fittings_still_block(self):
        other=copy.deepcopy(self.fits[0]);other.pop('mount');other['id']='other'
        self.assertFalse(fitting_layout_valid([other],self.p))
        p={**self.p,'obstacles':self.p['obstacles']+[dict(id='near-device',min=[-2,-2,28],max=[2,2,34])]}
        self.assertFalse(fitting_layout_valid(self.fits,p))

    def test_cloud_beyond_region_and_elbow_outside_original_footprint_block(self):
        self.points += [[0,0,70]];self.load()
        a,b=[f['ports'][1] for f in self.fits]
        box={**expanded(self.cloud,10.01),'id':self.cloud['id']}
        self.assertFalse(contact_allows(a['seat'],[0,0,90],box,approaches(a,b,self.p,self.fits)[1]))
        elbow=next(mounted(self.p['ports'][0],self.catalogue,'elbow'))
        vertices=np.asarray(elbow['obstacles'][0]['geometry']['vertices'])
        point=vertices[np.linalg.norm(vertices[:,:2],axis=1).argmax()]
        self.points.append(point.tolist());self.load()
        elbow=next(mounted(self.p['ports'][0],self.catalogue,'elbow'))
        self.assertFalse(fitting_check(elbow,self.cloud,self.p)['valid'])

    def test_clearance_keeps_external_cloud_and_socket_boundary(self):
        self.points += [[25,0,18],[0,0,70]];self.load()
        a,b=[f['ports'][1] for f in self.fits]
        contacts=approaches(a,b,self.p,self.fits)[1]
        outside=fitting_outside_gap(self.fits[0],self.cloud,self.p)
        self.assertGreater(outside,6);self.assertLess(outside,25)
        # A long straight includes a later obstacle, although the same straight
        # first passes legitimately through its scanned socket.
        self.assertEqual(segment_outside_distance(a['seat'],[0,0,90],self.cloud,contacts),0.)
        short=segment_outside_distance(a['seat'],[0,0,42],self.cloud,contacts)
        self.assertGreater(short,10);self.assertLess(short,30)


if __name__=='__main__':unittest.main()
